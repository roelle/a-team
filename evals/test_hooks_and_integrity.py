"""Hosts with a hooks file (downstream ask #19).

A hooks file rendered from the agent's bundle; a tool result that matches a
configured error pattern recorded as an error (the acceptance test); and an
install checked against the hashes it was installed with.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import hook_step, install_check, install_plugin  # noqa: E402


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({
        "error_patterns": [r"^ERROR\b", r"Traceback \(most recent call last\)"],
        "agents": [{"name": "coder", "error_patterns": ["^refused:"]}, {"name": "qa"}]}))
    (td / "inflight.json").write_text(json.dumps({"coder": {"ts": "T1", "msgs": []},
                                                  "qa": {"ts": "T1", "msgs": []}}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(tmp_path / "durable"))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_OBSERVER_CONFIG", raising=False)
    return td


def calls(td):
    return [json.loads(l) for l in (td / "events.jsonl").read_text().splitlines()
            if '"tool_call"' in l]


def test_a_result_matching_an_error_pattern_is_recorded_as_an_error(team):
    td = team
    hook_step.record(td, "coder", "run_command", {"command": "make"},
                     {"tool_response": "ERROR: build failed in step 3"})
    hook_step.record(td, "coder", "run_command", {"command": "ls"}, {"tool_response": "a.txt"})
    hook_step.record(td, "coder", "edit", {}, {"tool_response": "refused: read-only"})
    hook_step.record(td, "qa", "edit", {}, {"tool_response": "refused: read-only"})   # coder's pattern
    got = [(c["agent"], bool(c.get("error"))) for c in calls(td)]
    assert got == [("coder", True), ("coder", False), ("coder", True), ("qa", False)]
    assert calls(td)[0]["error"].startswith("ERROR: build failed")


def test_a_hooks_file_carries_the_agents_identity(team, tmp_path):
    out = tmp_path / "hooks.json"
    assert install_plugin.main(["--hooks-out", str(out), "--agent", "coder", "--team-dir", str(team)]) == 0
    doc = json.loads(out.read_text())["a-team"]
    pre = doc["PreToolUse"][0]["hooks"][0]
    assert pre["command"].endswith("-m ateam.hook_pre_tool_use")
    assert pre["env"]["ATEAM_AGENT"] == "coder" and pre["env"]["ATEAM_TEAM_DIR"] == str(team)
    assert doc["PostToolUse"][0]["hooks"][0]["command"].endswith("ateam.hook_step tool")
    assert doc["PreInvocation"][0]["command"].endswith("ateam.hook_step model")


def test_an_install_is_checked_against_what_was_installed(tmp_path):
    inst = tmp_path / "plugin"
    (inst / "ateam").mkdir(parents=True)
    for name in ("mcp_bus.py", "policy.py"):
        (inst / "ateam" / name).write_text(f"# {name}\n")
    assert install_check.integrity(inst) is None                 # no manifest yet
    install_check.write_manifest(inst)
    assert install_check.integrity(inst) == []
    (inst / "ateam" / "policy.py").write_text("# edited in place\n")
    (inst / "ateam" / "extra.py").write_text("")
    (inst / "ateam" / "mcp_bus.py").unlink()
    assert install_check.integrity(inst) == ["policy.py (changed)", "mcp_bus.py (gone)",
                                             "extra.py (added)"]
    r = subprocess.run([sys.executable, "-m", "ateam.doctor", "--integrity", str(inst)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 1 and "policy.py (changed)" in r.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
