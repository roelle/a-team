"""One gate before a tool call runs (downstream asks #29, #27, #26).

#29: a team's own validators see a call first; exit 1 denies with their
message, {"hold": true} holds it once. #27: roster mcp_server_tools lists
hold for flattened mcp_<server>_<tool> names and generic MCP calls alike, and
command_rules refuse per-program subcommands. #26: the shell write parser
follows `cd` and sees -o/--output/patch -d; readable_team_files and
read_exceptions open what refuse_paths and the record close, for reading.
"""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import mcp_base, policy  # noqa: E402


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    durable = tmp_path / "durable"
    (durable / "agents" / "qa").mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()
    keys = tmp_path / "answers"
    keys.mkdir()
    (keys / "key.json").write_text("{}")
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(durable))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    return td, tmp_path


def roster(td, **doc):
    (td / "roster.json").write_text(json.dumps({
        "agents": [{"name": "coder"}, {"name": "qa"}], **doc}))


def validator(tmp_path, body: str) -> list[str]:
    script = tmp_path / f"v{abs(hash(body))}.py"
    script.write_text("import json, sys\ncall = json.load(sys.stdin)\n" + body)
    return [sys.executable, str(script)]


def check(td, tool, args, agent="coder"):
    return policy.check_tool_policy(agent, tool, args, team_dir=td)


# --- 29: validators -----------------------------------------------------------------------

def test_a_validator_exiting_1_blocks_a_matching_post_and_shows_its_message(team, monkeypatch):
    td, tmp = team
    roster(td, validators=[{"tools": ["post_to_channel"], "command": validator(
        tmp, "if 'TODO' in call['args'].get('content', ''):\n"
             "    print('no TODOs in posts to #releases'); sys.exit(1)\n")}])
    monkeypatch.setenv("ATEAM_AGENT", "coder")
    out = mcp_base._held("post_to_channel", {"channel": "releases", "content": "TODO later"})
    assert out == "[refused by " + Path(sys.executable).name + ": no TODOs in posts to #releases]"
    assert mcp_base._held("post_to_channel", {"channel": "releases", "content": "done"}) == ""
    assert mcp_base._held("send_to_teammate", {"to": "qa", "content": "TODO"}) == ""   # not its tool


def test_a_validator_can_hold_a_call_once(team):
    td, tmp = team
    roster(td, validators=[{"tools": ["Bash"], "cli_regex": r"^git push", "command": validator(
        tmp, "print(json.dumps({'hold': True, 'note': 'Did qa approve this branch?'}))\n")}])
    first = check(td, "Bash", {"command": "git push origin feat"})
    assert first.startswith("[held:") and "Did qa approve" in first
    assert check(td, "Bash", {"command": "git push origin feat"}) is None     # the retry goes
    assert check(td, "Bash", {"command": "git status"}) is None               # not its regex


def test_a_validator_gets_the_files_a_call_names(team):
    td, tmp = team
    f = tmp / "work" / "doc.md"
    f.write_text("draft with lorem ipsum")
    roster(td, validators=[{"tools": ["Write", "write"], "resolve_file_refs": True, "command": validator(
        tmp, "if any('lorem' in t for t in call.get('files', {}).values()):\n"
             "    print('placeholder text left in'); sys.exit(1)\n")}])
    assert "placeholder text left in" in check(td, "write", {"file_path": str(f)})


def test_a_broken_validator_lets_the_call_go_and_says_so(team):
    td, tmp = team
    roster(td, validators=[{"tools": ["*"], "command": validator(tmp, "sys.exit(5)\n")}])
    assert check(td, "Bash", {"command": "ls"}) is None
    errors = [json.loads(l) for l in (td / "events.jsonl").read_text().splitlines()
              if '"validator_error"' in l]
    assert errors and "exit 5" in errors[0]["error"]


# --- 27: MCP tool lists and subcommand rules ----------------------------------------------

def test_a_disabled_mcp_tool_is_refused_however_it_is_called(team):
    td, _ = team
    roster(td, policy={"mcp_server_tools": {"github": {"disabled": ["delete_repo"]},
                                           "jira": {"enabled": ["get_issue"]}}})
    for tool, args in (("call_mcp_tool", {"server": "github", "tool": "delete_repo"}),
                       ("mcp_github_delete_repo", {}), ("mcp__github__delete_repo", {}),
                       ("github_delete_repo", {}), ("mcp_jira_create_issue", {})):
        out = check(td, tool, args)
        assert out and "mcp_server_tools" in out, tool
    assert check(td, "mcp_github_create_issue", {}) is None
    assert check(td, "mcp_jira_get_issue", {}) is None


def test_command_rules_refuse_a_subcommand(team):
    td, _ = team
    roster(td, policy={"command_rules": [
        {"program": "git", "deny": ["push", "tag"], "message": "Claude releases"},
        {"program": "gh", "allow": ["pr view", "issue list"]}]})
    assert "Claude releases" in check(td, "Bash", {"command": "cd x && git -C repo push origin main"})
    assert "Claude releases" in check(td, "Bash", {"command": "git tag -a v1"})
    assert check(td, "Bash", {"command": "git status && git log -1"}) is None
    assert check(td, "Bash", {"command": "gh pr view 12"}) is None
    assert "`gh pr merge" in check(td, "Bash", {"command": "gh pr merge 12"})


# --- 26: shell write targets and read exceptions ------------------------------------------

def test_cd_then_an_output_flag_into_another_agents_workspace_is_refused(team):
    """Downstream's acceptance test, as written."""
    td, tmp = team
    roster(td)
    mine = tmp / "durable" / "agents" / "coder"
    mine.mkdir(parents=True)
    out = check(td, "Bash", {"command": "cd ../qa && cc -o x main.c", "cwd": str(mine)})
    assert out and "qa's workspace" in out
    for cmd in ("cd ../qa && sort -o x data.txt", "cd ../qa && curl --output=x https://e.x",
                "patch -d ../qa -p1 < fix.diff"):
        assert check(td, "Bash", {"command": cmd, "cwd": str(mine)}), cmd
    assert check(td, "Bash", {"command": "cd ../qa && grep -o pattern notes.txt",
                              "cwd": str(mine)}) is None, "grep's -o is a switch"
    assert check(td, "Bash", {"command": "cc -o x main.c", "cwd": str(mine)}) is None


def test_read_exceptions_open_a_refused_path_for_reading_only(team):
    td, tmp = team
    keys = tmp / "answers"
    roster(td, policy={"refuse_paths": [str(keys)]},
           agents=[{"name": "coder"}, {"name": "qa", "read_exceptions": [str(keys)]}])
    assert check(td, "read", {"file_path": str(keys / "key.json")}, agent="coder")
    assert check(td, "read", {"file_path": str(keys / "key.json")}, agent="qa") is None
    assert check(td, "write", {"file_path": str(keys / "key.json")}, agent="qa")
    assert check(td, "Bash", {"command": f"cat {keys}/key.json"}, agent="qa") is None
    assert check(td, "Bash", {"command": f"echo x > {keys}/key.json"}, agent="qa")


def test_readable_team_files_may_be_read_and_nothing_else_in_the_record(team):
    td, tmp = team
    (td / "NORMS.md").write_text("# Norms")
    roster(td, workspaces=[str(tmp / "work")], policy={"readable_team_files": ["NORMS.md"]})
    assert check(td, "read", {"file_path": str(td / "NORMS.md")}) is None
    assert check(td, "read", {"file_path": str(td / "roster.json")})
    assert check(td, "write", {"file_path": str(td / "NORMS.md")})


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
