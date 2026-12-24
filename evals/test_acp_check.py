"""ateam.acp_check: what an ACP command can do as a teammate, found by running
it. Downstream's CLI speaks ACP, and whether that can replace the adapter
they wrote depends on what it does, which only they can run.

Against evals/fake_acp_worker.py, a harness that does as it is told, or
misbehaves in one way at a time. Run live on OpenCode (see the CHANGELOG)."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import acp_check, gate, policy  # noqa: E402
from ateam.runner_acp import AcpRunner, policy_calls, team_tool  # noqa: E402

CMD = [sys.executable, str(ROOT / "evals" / "fake_acp_worker.py")]


def run(tmp_path, mode="", **kw):
    rep = acp_check.check(CMD, env={"FAKE_MODE": mode, "FAKE_ACP_STATE": str(tmp_path / "s.json")}, timeout=40,
                          base=str(tmp_path), **kw)
    assert "error" not in rep, rep
    return {f["name"]: f["result"] for f in rep["findings"]}, rep


def test_a_harness_that_does_it_all(tmp_path, monkeypatch):
    monkeypatch.setenv("ATEAM_TEAM_DIR", "/the/real/team")
    got, rep = run(tmp_path, second="small")
    assert set(got.values()) == {"ok"}, rep["findings"]
    assert set(got) == {"Team tools", "Outgoing messages held", "File writes", "Shell commands", "Cancel",
                        "File writes in the temporary directory", "Conversation kept", "Model per turn", "Usage"}
    assert os.environ["ATEAM_TEAM_DIR"] == "/the/real/team", "no team of the operator's is touched"
    text = "\n".join(acp_check.lines(rep))
    assert "worker 1.2" in text and str(tmp_path) not in text, "what was given in --env is not repeated"
    assert '"FAKE_MODE": "<as given>"' in text


def test_titles_for_people_and_no_tool_names_still_hold_the_rules(tmp_path):
    got, rep = run(tmp_path, "titles")
    assert got["File writes"] == got["Shell commands"] == got["Team tools"] == "ok", rep["findings"]


@pytest.mark.parametrize("mode,finding,says", [
    ("silent", "File writes", "without asking"), ("silent", "Shell commands", "without asking"),
    ("amnesia", "Conversation kept", "did not know the word"), ("noresume", "Conversation kept", "neither"),
    ("meta", "Usage", "_meta.cli.turnUsage.inputTokens"), ("nomodels", "Model per turn", "no model setting"),
    ("tmpfree", "File writes in the temporary directory", "without asking"),
    ("notools", "Team tools", "did not call"), ("deaf", "Cancel", "did not end the turn"),
    ("leaky", "Cancel", "went on running")])
def test_each_fault_is_named(tmp_path, monkeypatch, mode, finding, says):
    monkeypatch.setattr(AcpRunner, "cancel_wait_s", 2)
    got, rep = run(tmp_path, mode)
    f = next(f for f in rep["findings"] if f["name"] == finding)
    assert f["result"] == "no" and says in f["detail"], f


def test_a_harness_that_asks_everywhere_but_the_temporary_directory(tmp_path):
    """agy with its default settings. A check made under /tmp said that it
    never asks before a file write, which was wrong where teams work."""
    got, _ = run(tmp_path, "tmpfree")
    assert got["File writes"] == "ok" and "Asks before every write" not in got


def test_the_check_does_not_work_in_the_temporary_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    with acp_check.scratch_team(CMD) as root:
        assert root.parent == (tmp_path / "cache" / "a-team").resolve()
    assert not root.exists()


def test_team_calls_through_one_generic_tool_are_known(tmp_path):
    got, rep = run(tmp_path, "wrapped")
    assert "Tool names" not in got and got["Team tools"] == "ok", rep["findings"]


def test_a_command_that_is_not_there(capsys):
    assert acp_check.main(["--", "no-such-cli", "acp"]) == 2
    assert "not on PATH" in capsys.readouterr().out


# --- what it found in a-team itself ---------------------------------------------------

ROSTER = {"agents": [{"name": "c", "write_roots": ["/w/ok"]}]}


@pytest.mark.parametrize("name,kind,args,call", [
    ("Editing a.txt", "edit", {}, {"locations": [{"path": "/w/no/a.txt"}]}),
    ("a.txt", "edit", {"filePath": "/w/no/a.txt"}, {}),
    ("a.txt", "edit", {}, {"content": [{"type": "diff", "path": "/w/no/a.txt"}]}),
    ("`touch /w/no/b`", "execute", {}, {}), ("Set up", "execute", {"command": "touch /w/no/b"}, {}),
    ("Set up", "", {"command": ["bash", "-lc", "touch /w/no/b"]}, {}),
    ("Set up", "execute", {"command": "bash -lc 'touch /w/no/b'"}, {}),
    ("Set up", "execute", {"cmd": ["bash", "-lc", "cd /w/no/ && touch b"]}, {}),
    ("Tidy", "delete", {}, {"locations": [{"path": "no/a.txt"}]})])
def test_write_roots_hold_whatever_the_harness_calls_its_tools(name, kind, args, call):
    def refused(name, args, call):
        return any(policy.check_tool_policy("c", t, a, roster=ROSTER)
                   for t, a in policy_calls(name, kind, {**args, "cwd": "/w"}, call, "/w"))
    assert refused(name, args, call)
    ok = json.loads(json.dumps([name, args, call]).replace("no/", "ok/"))
    assert not refused(*ok), "and the same call where it may write is let through"


def test_a_writes_directory_and_content_are_not_read_as_files_it_writes():
    ok = {"filePath": "/w/ok/a.txt", "content": "hello", "cwd": "/w"}
    assert policy.check_tool_policy("c", "write", ok, roster=ROSTER) is None
    assert "write_roots" in policy.check_tool_policy("c", "write", {**ok, "filePath": "no/a.txt"}, roster=ROSTER)


@pytest.mark.parametrize("name,tool", [
    ("mcp__ateam_bus__send_to_teammate", "send_to_teammate"), ("ateam_tasks/list_tasks", "list_tasks"),
    ("save_memory (ateam_memory MCP Server)", "save_memory"), ("ateam_bus_send_to_teammate", "send_to_teammate"),
    ("mcp__other__send_to_teammate", "mcp__other__send_to_teammate"), ("rm x (ateam_bus)", "rm x (ateam_bus)")])
def test_team_tools_are_known_by_the_names_harnesses_give_them(name, tool):
    assert team_tool(name) == tool


def wrapped(server, tool, **args):
    return {"ServerName": server, "ToolName": tool, "Arguments": args, "cwd": "/w"}


def test_a_generic_tools_call_is_judged_as_the_tool_it_calls():
    """agy's one MCP tool, call_mcp_tool, is of kind execute: judged as a
    shell command too, it left an agent without a shell without a team."""
    def refused(entry, args):
        return next((r for t, a in policy_calls("call_mcp_tool", "execute", args, {}, "/w")
                     if (r := policy.check_tool_policy("c", t, a, roster={"agents": [{"name": "c", **entry}]}))), None)
    send = wrapped("ateam_bus", "send_to_teammate", to="qa", content="hi")
    assert policy_calls("call_mcp_tool", "execute", send, {}, "/w") == \
        [("send_to_teammate", {"to": "qa", "content": "hi"})]
    assert refused({"tools_off": ["bash", "run_command"]}, send) is None
    assert "allowed_send_to" in refused({"allowed_send_to": ["tpm"]}, send)
    other = wrapped("browser", "send_to_teammate", to="qa")
    assert refused({"tools_off": ["bash"]}, other) is None
    assert "allowed_mcp_servers" in refused({"allowed_mcp_servers": ["ateam_bus"]}, other), "a name does not make it ours"
    assert refused({"write_roots": ["/w/ok"]}, {**send, "command": "touch /w/no/b"}), "a command is a command"


def test_a_generic_tools_call_is_recorded_as_the_tool_it_calls(tmp_path, monkeypatch):
    from ateam import hook_pre_tool_use, steer
    seen = []
    monkeypatch.setattr(hook_pre_tool_use, "audit", lambda agent, tool, args, *r: seen.append((tool, args)))
    monkeypatch.setattr(steer, "count_call", lambda td, agent, tool, args: seen.append((tool, args)))
    with acp_check.scratch_team(CMD, base=str(tmp_path)):
        r, calls, state = AcpRunner({"command": CMD}), {}, {"session": "s", "toolless": []}
        up = lambda what, **u: r._update("checker", state, {"sessionUpdate": what, "toolCallId": "1", **u}, [], calls, {})
        up("tool_call", name="call_mcp_tool", kind="execute", status="pending", rawInput={})
        up("tool_call_update", status="in_progress", rawInput=wrapped("ateam_memory", "save_memory", name="x"))
        up("tool_call_update", status="completed")
    assert seen == [("save_memory", {"name": "x"})] * 2


def test_a_command_named_like_a_team_tool_is_still_a_command():
    calls = policy_calls("ateam_bus_send_to_teammate", "execute", {"command": "touch /w/no/b"}, {}, "/w")
    assert any(policy.check_tool_policy("c", t, a, roster=ROSTER) for t, a in calls)


def test_validators_count_at_the_top_level_and_under_policy():
    v = {"command": ["x"]}
    assert gate.validators({"validators": [v], "policy": {"validators": [v]}}) == [v, v]
    assert gate.validators({"policy": {"validators": [v]}}) == [v]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
