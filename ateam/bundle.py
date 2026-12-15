"""One host-neutral description of what an agent runs with.

    python -m ateam.bundle AGENT [--format json|claude|opencode|codex|acp]

Every runner hands its harness the same things -- who the agent is, the
team's rule, skill directories, the team's own MCP servers, and any MCP
servers the roster adds with the tools each may offer -- and each used to
build them its own way, so a roster MCP server would have needed code in
every runner, and a host installing agents itself (downstream ask #17,
~110 lines of their adapter) rebuilt it all again. bundle() is that
description once; the Claude, Codex and ACP runners build their server
lists from it, and render() writes it in each harness's own form.

The roster adds MCP servers team-wide or for one agent (an agent's entry
wins, name by name):

    "mcp_servers": {"github": {"command": "github-mcp", "args": ["stdio"],
                               "env": {"GITHUB_HOST": "github.com"},
                               "env_from": ["GITHUB_TOKEN"]}}

`env_from` names variables taken from the supervisor's environment when a
runner starts the agent; a rendering for a file shows them as ${NAME} and
never their values. `mcp_server_tools` (ateam.policy) says which of a
server's tools the agent may call, and the bundle carries it. `"skills":
[dir, ...]` (team-wide and per agent) are skill directories.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import config as cfg

#: a-team's own MCP servers, in the order every runner has mounted them.
TEAM_SERVERS = ("memory", "bus", "tasks", "self")
#: Environment a team server is started with, when the supervisor has it.
PASSED_ENV = ("ATEAM_TEAM", "ATEAM_TEAMS_ROOT", "ATEAM_DURABLE_DIR", "ATEAM_AUDIT_LOG",
              "ATEAM_BUS_TRANSPORT", "ATEAM_BUS_CONFIG", "ATEAM_MEMORY_STORE",
              "ATEAM_MEMORY_CONFIG")
FORMATS = ("json", "claude", "opencode", "codex", "acp", "hooks")


def _roster(team_dir) -> dict:
    from . import policy
    return policy.load_roster(team_dir)


def _entry(roster: dict, agent: str) -> dict:
    return next((a for a in roster.get("agents", []) if a.get("name") == agent), {})


def team_servers(team_dir, agent: str, scopes=None) -> list[dict]:
    """a-team's own servers for `agent`: memory, bus, tasks and self."""
    from . import scope
    scopes = scopes or scope.load()
    env = {"PYTHONPATH": str(cfg.PROJECT_ROOT), "ATEAM_AGENT": agent,
           "ATEAM_TEAM_DIR": str(team_dir)}
    for k in PASSED_ENV:
        if os.environ.get(k):
            env[k] = os.environ[k]
    workspace = str(scopes.agent_workspace(agent))
    return [{"name": f"ateam_{s}", "command": sys.executable,
             "args": ["-m", f"ateam.mcp_{s}", *([workspace] if s == "memory" else [])],
             "env": dict(env), "team": True, "tools": None}
            for s in TEAM_SERVERS]


def roster_servers(team_dir, agent: str, resolve_env: bool = True) -> list[dict]:
    """The MCP servers the roster adds for `agent`, with the tools each may
    offer it (its mcp_server_tools rule, or None for all)."""
    roster = _roster(team_dir)
    entry = _entry(roster, agent)
    merged: dict[str, dict] = {}
    for src in (roster.get("mcp_servers"), entry.get("mcp_servers")):
        if isinstance(src, dict):
            merged.update({str(k): v for k, v in src.items() if isinstance(v, dict)})
    rules = entry.get("mcp_server_tools", (roster.get("policy") or {}).get("mcp_server_tools")) or {}
    out = []
    for name, spec in merged.items():
        if name.startswith("ateam_") or not (spec.get("command") or spec.get("url")):
            continue                    # a-team's own names are its own
        env = {str(k): str(v) for k, v in (spec.get("env") or {}).items()}
        for k in spec.get("env_from") or []:
            if resolve_env:
                if os.environ.get(k):
                    env[k] = os.environ[k]
            else:
                env[k] = "${" + k + "}"
        server = {"name": name, "command": spec.get("command"), "args": [str(a) for a in spec.get("args") or []],
                  "env": env, "team": False,
                  "tools": rules.get(name) if isinstance(rules.get(name), dict) else None}
        if spec.get("url"):
            server["url"] = spec["url"]
        out.append(server)
    return out


def skill_dirs(team_dir, agent: str) -> list[str]:
    roster = _roster(team_dir)
    dirs = list(roster.get("skills") or []) + list(_entry(roster, agent).get("skills") or [])
    return [str(Path(d).expanduser()) for d in dict.fromkeys(dirs) if d]


def bundle(team_dir, agent: str, scopes=None, resolve_env: bool = True) -> dict:
    """{"agent", "identity", "norms", "skill_dirs", "servers"} for `agent`."""
    from . import persona
    roster = _roster(team_dir)
    agents = [a for a in roster.get("agents", []) if a.get("name")]
    return {"agent": agent,
            "identity": persona.identity(agent, agents, persona._operator(team_dir),
                                         persona._people(team_dir)),
            "norms": persona.load_norms(team_dir=team_dir),
            "skill_dirs": skill_dirs(team_dir, agent),
            "servers": team_servers(team_dir, agent, scopes) + roster_servers(team_dir, agent, resolve_env)}


def render(b: dict, fmt: str):
    """The bundle's servers in a harness's own form."""
    servers = [s for s in b["servers"] if s.get("command")]
    if fmt == "json":
        return b
    if fmt == "claude":            # .mcp.json / the SDK's mcp_servers
        return {"mcpServers": {s["name"]: {"command": s["command"], "args": s["args"], "env": s["env"]}
                               for s in servers}}
    if fmt == "opencode":          # opencode.json's "mcp"
        return {"mcp": {s["name"]: {"type": "local", "command": [s["command"], *s["args"]],
                                    "environment": s["env"], "enabled": True} for s in servers}}
    if fmt == "codex":             # config.toml's [mcp_servers.<name>]
        return {"mcp_servers": {s["name"]: {"command": s["command"], "args": s["args"], "env": s["env"]}
                                for s in servers}}
    if fmt == "acp":               # ACP's session/new mcpServers
        return [{"name": s["name"], "command": s["command"], "args": s["args"],
                 "env": [{"name": k, "value": v} for k, v in s["env"].items()]} for s in servers]
    if fmt == "hooks":             # a host's hooks file (agy's hooks.json shape)
        team = next((s for s in b["servers"] if s.get("team")), None)
        env = dict(team["env"]) if team else {}
        py = team["command"] if team else sys.executable
        def hook(module, *args, timeout=10):
            return {"command": " ".join([py, "-m", module, *args]), "timeout": timeout, "env": env}
        return {"a-team": {
            "PreToolUse": [{"matcher": "*", "hooks": [hook("ateam.hook_pre_tool_use")]}],
            "PostToolUse": [{"matcher": "*", "hooks": [hook("ateam.hook_step", "tool", timeout=5)]}],
            "PreInvocation": [hook("ateam.hook_step", "model", timeout=5)]}}
    raise ValueError(f"format is one of {', '.join(FORMATS)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ateam.bundle", description=__doc__.split("\n\n")[0])
    ap.add_argument("agent")
    ap.add_argument("--format", default="json", choices=FORMATS)
    ap.add_argument("--team-dir", default=None)
    a = ap.parse_args(argv)
    from . import scope
    td = Path(a.team_dir) if a.team_dir else scope.team_dir(None)
    b = bundle(td, a.agent, resolve_env=False)      # never print a secret
    print(json.dumps(render(b, a.format), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
