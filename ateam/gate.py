"""Validators: a team's own checks on a tool call, before it runs.

Shell parsing in ateam.policy will never be complete, and a team knows
rules no platform can: a domain linter for a file about to be written, a
house style for a post. Downstream (ask #29) kept these as a hook of their
own. So a roster may name commands that see a call first:

    "validators": [{"tools": ["post_to_channel", "Bash"],
                    "cli_regex": "^git push",        # optional: only shell
                                                     # commands matching it
                    "resolve_file_refs": true,       # optional: send the
                                                     # contents of files it names
                    "command": ["python3", "/srv/checks/house_style.py"]}]

The call goes to the command as JSON on stdin: {"agent", "tool", "args",
"cwd", "team_dir"} and, with resolve_file_refs, "files": {path: text} for
the files its arguments and command line name. Exit 0 lets it run. Exit 1
denies it, and the command's stdout is the reason the agent sees. Printing
{"hold": true, "note": "..."} holds it instead: the call is refused once
with the note, as a memory trigger holds one, and the same call made again
goes through. Anything else -- another exit code, a crash, a timeout -- is
recorded as a `validator_error` event and the call goes ahead: a broken
check must not stop a team.

`tools` names a-team's own tool names (post_to_channel, send_to_teammate)
or a harness's (Bash, run_command, write), as fnmatch patterns; a team
tool is gated inside its MCP server, so this holds on every host, and any
other tool wherever ateam.policy is asked (the hooks, the ACP plugin, the
Claude runner). The roster's operator model (ateam.operator_model) is a
validator too.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import filelock

TIMEOUT_S = 30
FILE_CHARS = 200_000
HOLD_DIR = "gate"


def validators(roster: dict) -> list[dict]:
    # At the roster's top level, or under "policy" with the other rules a
    # team sets: one put there used to be ignored without a word.
    raw, under = [r if isinstance(r, list) else [] for r in (
        (roster or {}).get("validators"), ((roster or {}).get("policy") or {}).get("validators"))]
    raw = raw + under
    return [v for v in raw if isinstance(v, dict) and isinstance(v.get("command"), list)
            and v["command"]]


def _command_text(args: dict) -> str:
    return str(args.get("command") or args.get("cmd") or args.get("CommandLine") or "")


def _applies(v: dict, tool: str, args: dict) -> bool:
    names = v.get("tools") or ["*"]
    if not any(fnmatch.fnmatchcase(tool, str(n)) or fnmatch.fnmatchcase(tool.lower(), str(n).lower())
               for n in names):
        return False
    rx = v.get("cli_regex")
    if rx:
        cmd = _command_text(args)
        try:
            return bool(cmd) and re.search(rx, cmd) is not None
        except re.error:
            return False
    return True


def _files(args: dict, cwd: str) -> dict[str, str]:
    from . import policy
    paths = list(policy._paths_in(args))
    cmd = _command_text(args)
    if cmd:
        paths += policy._shell_paths(cmd, cwd)
    out = {}
    for p in paths:
        try:
            if p.is_file() and str(p) not in out:
                out[str(p)] = p.read_text(encoding="utf-8", errors="replace")[:FILE_CHARS]
        except OSError:
            continue
    return out


def _key(agent: str, tool: str, args: dict) -> str:
    return hashlib.sha1(json.dumps([agent, tool, args], sort_keys=True, default=str)
                        .encode()).hexdigest()[:16]


def _held_before(team_dir, agent: str, key: str) -> bool:
    """Whether this exact call was held already; marks it if not."""
    path = Path(team_dir) / HOLD_DIR / f"{agent}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with filelock.locked(path):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        if key in state:
            return True
        state[key] = time.time()
        if len(state) > 500:                        # keep the newest
            state = dict(sorted(state.items(), key=lambda kv: kv[1])[-500:])
        path.write_text(json.dumps(state), encoding="utf-8")
        return False


def _record(team_dir, event: str, **fields) -> None:
    try:
        from .observer_file import FileObserver
        FileObserver({"team_dir": str(team_dir)}).record_event(event, **fields)
    except Exception:
        pass


def check(team_dir, agent: str, tool: str, args: dict | None, roster: dict | None = None,
          extra: list[dict] | None = None) -> str | None:
    """The refusal a validator gives this call, or None to let it run."""
    if not team_dir or not agent:
        return None
    if roster is None:
        from . import policy
        roster = policy.load_roster(team_dir)
    args = args or {}
    cwd = str(args.get("Cwd") or args.get("cwd") or os.getcwd())
    for v in validators(roster) + list(extra or []):
        if not _applies(v, tool, args):
            continue
        payload = {"agent": agent, "tool": tool, "args": args, "cwd": cwd, "team_dir": str(team_dir)}
        if v.get("resolve_file_refs"):
            payload["files"] = _files(args, cwd)
        name = v.get("name") or Path(str(v["command"][0])).name
        try:
            r = subprocess.run([str(a) for a in v["command"]], input=json.dumps(payload, default=str),
                               capture_output=True, text=True, timeout=float(v.get("timeout", TIMEOUT_S)))
        except (OSError, subprocess.SubprocessError) as e:
            _record(team_dir, "validator_error", agent=agent, tool=tool, validator=name, error=str(e)[:300])
            continue
        out = (r.stdout or "").strip()
        verdict = None
        if out.startswith("{"):
            try:
                verdict = json.loads(out)
            except ValueError:
                verdict = None
        if isinstance(verdict, dict) and verdict.get("hold"):
            if _held_before(team_dir, agent, _key(agent, tool, args)):
                continue
            note = str(verdict.get("note") or "").strip()
            return (f"[held: this {tool} call did not run. {name} has something on it:\n"
                    f"{note}\nMake the call again, changed if it says so; that one goes through]")
        if r.returncode == 0:
            continue
        if r.returncode == 1:
            reason = out or (r.stderr or "").strip() or f"{name} refused it"
            return f"[refused by {name}: {reason}]"
        _record(team_dir, "validator_error", agent=agent, tool=tool, validator=name,
                error=f"exit {r.returncode}: {(r.stderr or out)[:300]}")
    return None
