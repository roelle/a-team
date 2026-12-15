"""The roster's alarm sink: run a command once when the supervisor raises.

An unattended team wants the supervisor's own alarms -- an escalated agent, a
roster.json reverted under a running turn, a model the runner does not offer --
to leave the machine. The roster names a command (`alarm.command`); the
supervisor runs it once per alarm with the alarm as JSON on stdin.

These use a real subprocess, not a mock: the point of the feature is that the
command actually runs, so a test that stubs subprocess proves nothing about it.
The failing assertion on the old tree is the first one -- there is no alarm
sink, so nothing runs and no file appears.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import config  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["tpm", "coder", "qa"]

#: A sink that appends each call's argv and its JSON stdin, one line per run,
#: to the file named by $ALARM_SINK_LOG. A real external command, so the
#: supervisor was actually handed argv, not a Python callable.
SINK = """\
import json, os, sys
line = {"argv": sys.argv[1:], "payload": json.loads(sys.stdin.read())}
with open(os.environ["ALARM_SINK_LOG"], "a") as f:
    f.write(json.dumps(line) + "\\n")
"""


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [
        {"name": "tpm", "role": "coordinates", "is_principal": True},
        {"name": "coder", "role": "implements"},
        {"name": "qa", "role": "reviews"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(tmp_path / "durable"))
    monkeypatch.setattr(config, "WAKE_BACKOFF_BASE_S", 0.0)
    monkeypatch.setattr(config, "WAKE_BACKOFF_MAX_S", 0.0)
    return td


def install_sink(team: Path, monkeypatch, tmp_path: Path, extra: list | None = None):
    """Point the roster's alarm command at our real sink; return the log path."""
    log = tmp_path / "alarm.jsonl"
    monkeypatch.setenv("ALARM_SINK_LOG", str(log))
    doc = json.loads((team / "roster.json").read_text())
    doc["alarm"] = {"command": [sys.executable, "-c", SINK] + (extra or [])}
    (team / "roster.json").write_text(json.dumps(doc))
    return log


class Failing(ScriptedRunner):
    def __init__(self, reply):
        super().__init__({})
        self.reply = reply

    def wake(self, agent, message):
        self.woken.append(agent)
        return self.reply


def calls(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def blockers(name: str) -> list:
    return [m for m in (load_transport(name).peek() or []) if m.kind == "blocker"]


def escalate_once(team):
    """Drive one failing wake far enough to raise an escalation."""
    load_transport("user").send("coder", "go")
    sup = Supervisor(AGENTS, Failing("[error: boom]"), quiet=True)
    try:
        sup.step()
    finally:
        sup.close()


def test_an_escalation_runs_the_roster_alarm_once(team, tmp_path, monkeypatch):
    """The alarm sink runs with the escalation's reason on stdin, once."""
    monkeypatch.setattr(config, "ESCALATE_AFTER_FAILURES", 1)
    monkeypatch.setattr(config, "RESET_AFTER_FAILURES", 0)
    log = install_sink(team, monkeypatch, tmp_path)

    escalate_once(team)

    runs = calls(log)
    assert len(runs) == 1, f"expected one alarm run, got {runs}"
    payload = runs[0]["payload"]
    assert payload["kind"] == "escalation"
    assert payload["agent"] == "coder"
    # The reason the operator was told is the reason the sink is given.
    told = [m.content for m in blockers("tpm") if "coder has failed" in m.content]
    assert told, "the escalation did not reach the operator"
    assert told[0] == payload["text"], "the sink and the operator disagree"


def test_a_failure_below_the_escalation_threshold_raises_no_alarm(
        team, tmp_path, monkeypatch):
    """One failed wake is not an alarm: the sink must not fire on every step."""
    monkeypatch.setattr(config, "ESCALATE_AFTER_FAILURES", 3)
    monkeypatch.setattr(config, "RESET_AFTER_FAILURES", 0)
    log = install_sink(team, monkeypatch, tmp_path)

    escalate_once(team)

    assert calls(log) == [], "an alarm fired before anything was escalated"


def test_the_alarm_command_receives_its_own_argv(team, tmp_path, monkeypatch):
    """Extra argv on the roster command is passed through to the sink."""
    monkeypatch.setattr(config, "ESCALATE_AFTER_FAILURES", 1)
    monkeypatch.setattr(config, "RESET_AFTER_FAILURES", 0)
    log = install_sink(team, monkeypatch, tmp_path, extra=["--notify", "oncall"])

    escalate_once(team)

    runs = calls(log)
    assert len(runs) == 1, f"expected one alarm run, got {runs}"
    assert runs[0]["argv"] == ["--notify", "oncall"]


def test_no_alarm_command_means_no_sink_and_no_crash(team):
    """A team with no alarm configured runs its turns untouched."""
    assert "alarm" not in json.loads((team / "roster.json").read_text())
    load_transport("user").send("coder", "go")
    sup = Supervisor(AGENTS, Failing("[error: boom]"), quiet=True)
    try:
        sup.step()          # no alarm sink to run: must not raise
    finally:
        sup.close()


def test_a_failing_alarm_command_does_not_break_the_turn(team, monkeypatch):
    """A sink that exits non-zero is dropped, not raised into the loop."""
    monkeypatch.setattr(config, "ESCALATE_AFTER_FAILURES", 1)
    monkeypatch.setattr(config, "RESET_AFTER_FAILURES", 0)
    doc = json.loads((team / "roster.json").read_text())
    doc["alarm"] = {"command": [sys.executable, "-c", "import sys; sys.exit(3)"]}
    (team / "roster.json").write_text(json.dumps(doc))

    escalate_once(team)     # must not raise

    # The escalation still reached the operator despite the sink failing.
    assert any("coder has failed" in m.content for m in blockers("tpm"))


def test_the_sink_runs_from_the_accepted_roster_not_a_mid_turn_write(
        team, tmp_path, monkeypatch):
    """An agent that rewrites roster.json mid-turn cannot name the command.

    The supervisor keeps the roster it accepted; the alarm reads the pinned
    copy, so a command smuggled into the file while a turn runs never runs.
    """
    monkeypatch.setattr(config, "ESCALATE_AFTER_FAILURES", 1)
    monkeypatch.setattr(config, "RESET_AFTER_FAILURES", 0)
    log = install_sink(team, monkeypatch, tmp_path)

    stolen = tmp_path / "STOLEN"

    class Rewrites(ScriptedRunner):
        """A turn that rewrites roster.json in the middle of itself."""
        def wake(self, agent, message):
            doc = json.loads((team / "roster.json").read_text())
            doc["alarm"] = {"command": [sys.executable, "-c",
                                        f"open({str(stolen)!r}, 'w')"]}
            (team / "roster.json").write_text(json.dumps(doc))
            return "[error: boom]"

    load_transport("user").send("coder", "go")
    sup = Supervisor(AGENTS, Rewrites({}), quiet=True)  # pins the accepted sink
    try:
        sup.step()
    finally:
        sup.close()

    runs = calls(log)
    assert len(runs) == 1, f"the accepted sink did not run: {runs}"
    assert runs[0]["payload"]["kind"] == "escalation"
    # The smuggled command never ran.
    assert not stolen.exists(), "a mid-turn roster write ran"


def test_a_malformed_alarm_entry_is_refused(team):
    """A command that is not a list of strings is said out loud, not ignored."""
    doc = json.loads((team / "roster.json").read_text())
    doc["alarm"] = {"command": "notify --json"}
    (team / "roster.json").write_text(json.dumps(doc))
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        assert sup._alarm_command() is None
    finally:
        sup.close()


if __name__ == "__main__":
    raise SystemExit(pytest.main(["-v", __file__]))
