"""HostRunner's activity probe (downstream ask #16).

A long turn that is plainly still working -- a build writing files, a test
run -- hits the runner's wall-clock `timeout` and is cancelled and reported as
a failure. The activity probe lets the host say "still working": the glob's
newest matching file moved, or a command exited 0. Fresh activity buys another
`timeout`, never past `activity_cap` from the turn's start, so the cap -- not
the clock -- ends a turn whose work never stops.

These drive the real fake host (`evals/fixture_host.py`) in a subprocess and a
real file whose mtime a thread moves, so the probe reads the filesystem the
way it will in production, not a value assembled in the test.
"""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam.runner_host import HostRunner  # noqa: E402

HOST = str(ROOT / "evals" / "fixture_host.py")


@pytest.fixture
def host(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [
        {"name": "coder", "role": "implements", "model": "roster-model"}]}))
    signals = tmp_path / "signals"
    signals.mkdir()
    log = tmp_path / "host.jsonl"
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("FAKE_HOST_LOG", str(log))
    monkeypatch.setenv("FAKE_HOST_SIGNALS", str(signals))
    monkeypatch.setenv("FAKE_HOST_DELAY", "0")
    for k in ("FAKE_HOST_HANG", "FAKE_HOST_FAIL"):
        monkeypatch.delenv(k, raising=False)
    config = {
        "start": [sys.executable, HOST, "start", "--agent", "{agent}",
                  "--model", "{model}", "--prompt", "{prompt}"],
        "deliver": [sys.executable, HOST, "send", "--conversation", "{conversation}",
                    "--message", "{message}"],
        "cancel": [sys.executable, HOST, "cancel", "{conversation}"],
        "signal_dir": str(signals), "poll_seconds": 0.05,
        "model_map": {"*": "default-model"},
    }
    return td, log, config


def resumed(config):
    """A runner whose agent already has a conversation, so `wake` delivers the
    turn directly -- no primer turn to wait through."""
    runner = HostRunner(config)
    runner.remember_conversation("coder", "conv-1")
    return runner


class Toucher:
    """Rewrite a file's mtime on an interval, from a thread, until stopped."""

    def __init__(self, path: Path, every: float = 0.15):
        self.path, self.every, self._stop = path, every, threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            self.path.write_text(str(time.time()))
            self._stop.wait(self.every)

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("0")
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join(timeout=2)


def test_a_glob_probe_that_keeps_moving_is_not_cut_off_at_the_timeout(host, monkeypatch):
    """The bug the ask names: a turn longer than `timeout` whose probe file
    keeps changing. On old code the probe is ignored and the turn times out."""
    td, log, config = host
    monkeypatch.setenv("FAKE_HOST_DELAY", "2.5")          # the turn takes 2.5s
    config.update(timeout=1, activity_cap=10, activity={"glob": "work/out.txt"})
    runner = resumed(config)
    with Toucher(td / "work" / "out.txt"):
        reply = runner.wake("coder", "a long build")
    assert reply == "", f"a working turn was cut off: {reply!r}"


def test_the_probe_cannot_keep_a_turn_past_the_cap(host, monkeypatch):
    """Even a probe that changes forever stops at `activity_cap`, and the turn
    is a timeout -- the bound is the cap, not the clock."""
    td, log, config = host
    monkeypatch.setenv("FAKE_HOST_HANG", "1")             # the turn never ends
    config.update(timeout=1, activity_cap=1.6, activity={"glob": "work/*"})
    runner = resumed(config)
    with Toucher(td / "work" / "out.txt", every=0.05):
        t0 = time.monotonic()
        reply = runner.wake("coder", "never finishes")
        elapsed = time.monotonic() - t0
    assert "timed out" in reply, reply
    assert 1.5 <= elapsed < 3.0, f"not bounded at the cap: {elapsed:.2f}s"


def test_no_probe_leaves_the_deadline_exactly_as_it_was(host, monkeypatch):
    """Off unless configured: with no `activity`, the turn times out at
    `timeout`."""
    td, log, config = host
    monkeypatch.setenv("FAKE_HOST_HANG", "1")
    config["timeout"] = 1
    runner = resumed(config)
    t0 = time.monotonic()
    reply = runner.wake("coder", "hangs")
    assert "timed out" in reply and time.monotonic() - t0 < 2.0


def test_a_cap_no_larger_than_the_timeout_is_a_no_op(host, monkeypatch):
    """A cap that cannot exceed one timeout buys nothing."""
    td, log, config = host
    monkeypatch.setenv("FAKE_HOST_HANG", "1")
    config.update(timeout=1, activity_cap=1, activity={"glob": "work/*"})
    runner = resumed(config)
    with Toucher(td / "work" / "out.txt"):
        t0 = time.monotonic()
        reply = runner.wake("coder", "quick")
    assert "timed out" in reply and time.monotonic() - t0 < 2.0


def test_the_command_probe_extends_only_on_exit_zero(host):
    config = {
        "start": ["true"], "deliver": ["true"], "signal_dir": str(Path("/tmp")),
        "activity": {"command": [sys.executable, "-c", "import sys; sys.exit(0)"]},
        "activity_cap": 5,
    }
    assert HostRunner(config)._activity_probe({"agent": "coder"}) is True
    config["activity"] = {"command": [sys.executable, "-c", "import sys; sys.exit(1)"]}
    assert HostRunner(config)._activity_probe({"agent": "coder"}) is False


def test_the_command_probe_gets_the_turns_conversation(host, monkeypatch):
    """The probe's `{conversation}` is filled from the turn it is asking
    about, exactly as start and deliver fill theirs. A probe run with no turn
    has nothing to fill, so a placeholder there stays literal -- that is not a
    turn, and the runner does not guess one."""
    td, log, config = host
    seen = td / "probe-argv.txt"
    config.update(timeout=1, activity_cap=30,
                  activity={"command": [sys.executable, "-c",
                                        "import sys,pathlib;"
                                        "pathlib.Path(sys.argv[1]).write_text("
                                        "'|'.join(sys.argv[2:]));"
                                        "sys.exit(1)",
                                        str(seen), "{conversation}", "{agent}"]})
    runner = resumed(config)
    monkeypatch.setenv("FAKE_HOST_HANG", "1")
    t0 = time.monotonic()
    reply = runner.wake("coder", "hi")
    assert "timed out" in reply and time.monotonic() - t0 < 3.5
    assert seen.read_text() == "conv-1|coder"


def test_a_probe_without_a_turn_leaves_the_placeholder_alone(host):
    """Called outside any turn there is no conversation to fill, so the
    literal is left, not blanked or guessed."""
    td, log, config = host
    seen = td / "bare-probe.txt"
    config.update(activity={"command": [sys.executable, "-c",
                                        "import sys,pathlib;"
                                        "pathlib.Path(sys.argv[1]).write_text("
                                        "sys.argv[2]);sys.exit(1)",
                                        str(seen), "{conversation}"]})
    HostRunner(config)._activity_probe()
    assert seen.read_text() == "{conversation}"


def test_a_failing_probe_command_is_logged_once_and_is_not_activity(host, monkeypatch):
    td, log, config = host
    monkeypatch.setenv("FAKE_HOST_HANG", "1")
    config.update(timeout=1, activity_cap=5,
                  activity={"command": ["/nonexistent/probe/bin"]})
    runner = resumed(config)
    t0 = time.monotonic()
    reply = runner.wake("coder", "hi")
    assert "timed out" in reply and time.monotonic() - t0 < 2.0
    events = [json.loads(l) for l in (td / "events.jsonl").read_text().splitlines()
              if '"host_activity"' in l]
    assert len(events) == 1 and "No such file" in events[0]["error"]


if __name__ == "__main__":
    sys.exit(pytest.main(["-v", __file__]))
