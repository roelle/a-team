"""Host presets as data (downstream ask #25).

Acceptance: a Stop payload without usage still yields context_tokens; a
subagent's tool call is attributed to its parent agent.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def host(tmp_path):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({
        "agents": [{"name": "coder", "tools_off": ["delete_file"]}, {"name": "qa"}]}))
    (td / "conversations.json").write_text(json.dumps({"coder": "conv-1", "qa": "conv-2"}))
    sessions = tmp_path / "host" / "sessions"
    (sessions / "conv-1").mkdir(parents=True)
    (sessions / "conv-1" / "log.jsonl").write_text(
        json.dumps({"step": 1, "usage": {"input": 10, "context_window_used": 1000}}) + "\n"
        + json.dumps({"step": 2, "usage": {"input": 12, "output": 40, "context_window_used": 52_000},
                      "model": {"id": "lsp-strong"}}) + "\n")
    (sessions / "sub-9").mkdir()
    (sessions / "sub-9" / "meta.json").write_text(json.dumps({"parent": {"id": "conv-1"}}))
    preset = tmp_path / "myhost.json"
    preset.write_text(json.dumps({
        "transcript": {"path": str(sessions / "{conversation}" / "*.jsonl"),
                       "tokens": {"input_tokens": "usage.input", "output_tokens": "usage.output",
                                  "context_tokens": "usage.context_window_used"},
                       "model": "model.id"},
        "parents": {"file": str(sessions / "{conversation}" / "meta.json"), "paths": ["parent.id"]}}))
    signals = tmp_path / "signals"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("ATEAM_")},
           "PYTHONPATH": str(ROOT), "ATEAM_TEAM_DIR": str(td), "ATEAM_SIGNAL_DIR": str(signals),
           "ATEAM_HOST_PRESET": str(preset)}
    return td, signals, env, preset


def run(module, payload, env):
    return subprocess.run([sys.executable, "-m", module], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, cwd=ROOT)


def test_a_stop_payload_without_usage_still_yields_context_tokens(host):
    td, signals, env, _ = host
    run("ateam.hook_stop", {"conversation_id": "conv-1"}, env)
    line = json.loads((signals / "conv-1.jsonl").read_text().splitlines()[-1])
    assert line["context_tokens"] == 52_000 and line["output_tokens"] == 40
    assert line["model"] == "lsp-strong"
    run("ateam.hook_stop", {"conversation_id": "conv-1", "usage": {"context_tokens": 7}}, env)
    assert json.loads((signals / "conv-1.jsonl").read_text().splitlines()[-1])["context_tokens"] == 7


def test_a_subagents_call_is_its_parent_agents(host):
    td, _, env, _ = host
    # sub-9 is no team conversation; its meta file names conv-1, coder's
    r = run("ateam.hook_pre_tool_use", {"conversation_id": "sub-9", "tool_name": "delete_file",
                                        "tool_input": {"path": "x"}}, env)
    assert r.returncode == 2 and "not available to coder" in r.stdout
    # and without a preset, from the payload's own parent key
    env2 = {k: v for k, v in env.items() if k != "ATEAM_HOST_PRESET"}
    r = run("ateam.hook_pre_tool_use", {"conversation_id": "sub-7", "parentConversationId": "conv-1",
                                        "tool_name": "delete_file", "tool_input": {}}, env2)
    assert r.returncode == 2


def test_the_preset_sets_how_the_hook_answers(host):
    td, _, env, preset = host
    doc = json.loads(preset.read_text())
    doc.update(allow_json=False, exit_zero=True)
    preset.write_text(json.dumps(doc))
    ok = run("ateam.hook_pre_tool_use", {"conversation_id": "conv-2", "tool_name": "read", "tool_input": {}}, env)
    assert ok.returncode == 0 and ok.stdout.strip() == ""
    no = run("ateam.hook_pre_tool_use", {"conversation_id": "conv-1", "tool_name": "delete_file",
                                         "tool_input": {}}, env)
    assert no.returncode == 0 and json.loads(no.stdout.splitlines()[0])["decision"] == "deny"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
