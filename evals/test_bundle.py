"""One bundle per agent, rendered by every runner (downstream ask #17).

Acceptance: two runners render the same bundle, and a roster MCP server
added once reaches both with no runner code.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import bundle  # noqa: E402
from ateam.runner_acp import AcpRunner  # noqa: E402
from ateam.runner_claude import ClaudeRunner  # noqa: E402
from ateam.runner_codex import CodexRunner  # noqa: E402


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "NORMS.md").write_text("# Norms\nBe kind.\n")
    (td / "roster.json").write_text(json.dumps({
        "mcp_servers": {"github": {"command": "github-mcp", "args": ["stdio"],
                                   "env": {"GITHUB_HOST": "github.com"}, "env_from": ["GITHUB_TOKEN"]}},
        "skills": [str(tmp_path / "skills")],
        "agents": [{"name": "coder", "role": "builds",
                    "mcp_servers": {"jira": {"command": "jira-mcp"}},
                    "mcp_server_tools": {"jira": {"enabled": ["get_issue"]}}},
                   {"name": "qa", "role": "reviews"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(tmp_path / "durable"))
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret_value")
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    return td


def as_set(servers):
    return {s["name"]: (s["command"], tuple(s["args"]),
                        tuple(sorted((e["name"], e["value"]) if isinstance(e, dict) else e
                                     for e in (s["env"] if isinstance(s["env"], list) else s["env"].items()))))
            for s in servers}


def test_two_runners_render_the_same_bundle(team):
    acp = as_set(AcpRunner({"agent": "opencode"})._mcp_servers("coder"))
    claude = as_set([{"name": k, **v} for k, v in ClaudeRunner({})._mcp_servers("coder").items()])
    codex = CodexRunner({})._mcp_servers("coder")
    assert acp == claude
    assert set(codex) == set(acp)
    assert set(acp) == {"ateam_memory", "ateam_bus", "ateam_tasks", "ateam_self", "github", "jira"}


def test_a_roster_server_reaches_every_runner_with_its_rules(team):
    assert "jira" not in as_set(AcpRunner({"agent": "opencode"})._mcp_servers("qa"))  # coder's own
    codex = CodexRunner({})._mcp_servers("coder")
    assert codex["jira"]["enabled_tools"] == ["get_issue"]
    assert codex["github"]["env"]["GITHUB_TOKEN"] == "ghp_secret_value"   # started with it
    assert "mcp__github__*" in ClaudeRunner({})._allowed("coder")


def test_a_rendering_for_a_file_never_holds_a_secret(team):
    out = subprocess.run([sys.executable, "-m", "ateam.bundle", "coder", "--format", "opencode",
                          "--team-dir", str(team)], capture_output=True, text=True,
                         env={**__import__("os").environ, "PYTHONPATH": str(ROOT)})
    assert out.returncode == 0, out.stderr
    doc = json.loads(out.stdout)
    assert doc["mcp"]["github"]["environment"]["GITHUB_TOKEN"] == "${GITHUB_TOKEN}"
    assert "ghp_secret_value" not in out.stdout
    assert doc["mcp"]["github"]["command"] == ["github-mcp", "stdio"]


def test_the_bundle_carries_identity_norms_and_skills(team, tmp_path):
    b = bundle.bundle(team, "coder", resolve_env=False)
    assert b["identity"].startswith("You are 'coder'") and "Be kind." in b["norms"]
    assert b["skill_dirs"] == [str(tmp_path / "skills")]
    assert [s["name"] for s in b["servers"] if not s["team"]] == ["github", "jira"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
