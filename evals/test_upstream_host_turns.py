"""The same downstream team's host requests (priority 3).

12. A model that left a background command running (a run_command waiting
    on stdin) sent its final reply and stopped; the host's stop hook waited
    for the command, the turn hit its 900 s timeout, and its mail was
    redelivered: seven false failures in two days. HostRunner's
    "idle_finish" sees a final reply sitting idle, ends the turn, and
    cancels what was left.
13. Turns the operator starts in the agent's own pane got neither the
    operator's reminder nor the memory nudge, so the team kept a hook of its
    own. hook_step's model hook adds them from the roster: the reminder at
    the start of each such turn, the nudge once per crossing.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import hook_step, triggers  # noqa: E402
from ateam.runner_host import HostRunner  # noqa: E402

HOST = str(ROOT / "evals" / "fixture_host.py")


@pytest.fixture
def host(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [
        {"name": "tpm", "role": "coordinates"}, {"name": "coder", "role": "implements"}]}))
    signals = tmp_path / "signals"
    signals.mkdir()
    log = tmp_path / "host.jsonl"
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("FAKE_HOST_LOG", str(log))
    monkeypatch.setenv("FAKE_HOST_SIGNALS", str(signals))
    monkeypatch.setenv("FAKE_HOST_DELAY", "0.1")
    for k in ("FAKE_HOST_HANG", "FAKE_HOST_FAIL"):
        monkeypatch.delenv(k, raising=False)
    step = tmp_path / "step.json"
    config = {
        "start": [sys.executable, HOST, "start", "--agent", "{agent}",
                  "--model", "{model}", "--prompt", "{prompt}"],
        "deliver": [sys.executable, HOST, "send", "--conversation", "{conversation}",
                    "--message", "{message}"],
        "cancel": [sys.executable, HOST, "cancel", "{conversation}"],
        "signal_dir": str(signals), "timeout": 3, "poll_seconds": 0.05,
        "idle_finish": {"last_step": [sys.executable, "-c",
                                      f"print(open({str(step)!r}).read())"],
                        "after": 0.3, "every": 0.05},
    }
    return td, log, config, step, signals


def events(td, kind):
    return [json.loads(l) for l in (td / "events.jsonl").read_text().splitlines()
            if f'"{kind}"' in l]


# --- 12. a final reply the stop hook never reports ------------------------------------------

def test_a_final_reply_left_idle_ends_the_turn_and_cancels_what_was_left(host, monkeypatch):
    td, log, config, step, signals = host
    runner = HostRunner(config)
    runner.wake("coder", "warm up")
    monkeypatch.setenv("FAKE_HOST_HANG", "1")              # the hook never fires
    step.write_text(json.dumps({"kind": "reply", "text": "Done; the build is running."}))
    t0 = time.monotonic()
    assert runner.wake("coder", "start the build and tell me") == ""
    assert time.monotonic() - t0 < 2.5                      # not the 3 s timeout
    assert [json.loads(l)["call"] for l in log.read_text().splitlines()][-1] == "cancel"
    assert events(td, "turn")[-1].get("ended_by") == "idle_reply"
    assert not events(td, "failure") if (td / "events.jsonl").exists() else True
    # the hook's line for that turn arrives late: not a turn of the host's own
    entry = json.loads((td / "conversations.json").read_text())["coder"]
    conv = entry.get("session") if isinstance(entry, dict) else entry
    with (signals / f"{conv}.jsonl").open("a") as f:
        f.write(json.dumps({"input_tokens": 5}) + "\n")
    monkeypatch.delenv("FAKE_HOST_HANG")
    runner.wake("coder", "next")
    assert not [e for e in events(td, "turn") if e.get("started_by") == "host"]


def test_a_step_still_calling_tools_is_not_taken_for_the_end(host, monkeypatch):
    td, log, config, step, signals = host
    runner = HostRunner(config)
    runner.wake("coder", "warm up")
    monkeypatch.setenv("FAKE_HOST_HANG", "1")
    step.write_text(json.dumps({"kind": "reply", "tool_calls": [{"name": "run_command"}]}))
    assert "timed out" in runner.wake("coder", "go")


def test_without_idle_finish_nothing_changes(host, monkeypatch):
    td, log, config, step, signals = host
    del config["idle_finish"]
    runner = HostRunner(config)
    runner.wake("coder", "warm up")
    monkeypatch.setenv("FAKE_HOST_HANG", "1")
    step.write_text(json.dumps({"kind": "reply"}))
    assert "timed out" in runner.wake("coder", "go")


# --- 13. turns the operator starts in the host -----------------------------------------------

@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    td.mkdir()
    (td / "roster.json").write_text(json.dumps({
        "direct_reminder": "Answer me here, and say which branch you are on.",
        "memory_nudge_tokens": 100_000,
        "agents": [{"name": "coder"}, {"name": "qa", "direct_reminder": ""}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    return td


def test_the_reminder_comes_at_the_start_of_each_turn_in_the_host(team):
    first = hook_step.direct(team, "coder", now=1000)
    assert first == "[Reminder from the operator] Answer me here, and say which branch you are on."
    assert hook_step.direct(team, "coder", now=1010) == ""             # same turn, next step
    hook_step.direct(team, "coder", step_only=True, now=1065)          # a long tool call
    assert hook_step.direct(team, "coder", now=1070) == ""
    assert hook_step.direct(team, "coder", now=1200).startswith("[Reminder")   # a new turn
    assert hook_step.direct(team, "qa", now=1000) == ""                # turned off for qa


def test_a_wake_gets_it_from_the_supervisor_not_the_hook(team):
    (team / "inflight.json").write_text(json.dumps({"coder": {"msgs": []}}))
    assert hook_step.direct(team, "coder", now=1000) == ""


def test_the_memory_nudge_comes_once_per_crossing(team):
    triggers.note_context(team, "coder", 150_000)
    out = hook_step.direct(team, "coder", now=1000)
    assert "holds 150,000 tokens" in out and "save_memory" in out
    assert "holds" not in hook_step.direct(team, "coder", now=2000)
    triggers.note_context(team, "coder", 40_000)                      # compacted
    assert "holds" not in hook_step.direct(team, "coder", now=3000)
    triggers.note_context(team, "coder", 120_000)
    assert "holds 120,000 tokens" in hook_step.direct(team, "coder", now=4000)


def test_a_turn_taken_in_the_host_ui_records_how_full_the_context_is(host):
    td, log, config, step, signals = host
    runner = HostRunner(config)
    runner.wake("coder", "warm up")
    entry = json.loads((td / "conversations.json").read_text())["coder"]
    conv = entry.get("session") if isinstance(entry, dict) else entry
    with (signals / f"{conv}.jsonl").open("a") as f:
        f.write(json.dumps({"context_tokens": 77_000}) + "\n")      # the operator's own turn
    runner.wake("coder", "next")
    host_turns = [e for e in events(td, "turn") if e.get("started_by") == "host"]
    assert host_turns and host_turns[-1]["context_tokens"] == 77_000


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
