"""A team gone quiet with work in hand (theseus, 2026-12-17).

Only waking mail starts a turn. coder ended a turn with "Item (2) IN
PROGRESS ... Next: run least_squares" in a status post, its conversation was
handed over at the size limit in the same moment, and nothing woke anyone
for 16 hours, until the operator asked what was going on. The day before,
syseng asked coder for the Python port in a status post and the thread sat
the same way. Now, once no turn has run and nothing waking has waited for
ten minutes, whoever spoke last on an open task is reminded of it.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import channels, tasks  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["tpm", "coder", "syseng"]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "teams" / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({
        "people": ["Claude"], "agents": [{"name": a, "role": a} for a in AGENTS]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    channels.create(td, "thesis", AGENTS)
    tid = tasks.create(td, "thesis", "Rebuild the figure scripts", owner="syseng")["id"]
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    yield td, tid, sup
    sup.close()


def read(agent):
    """What waits for `agent`, read and taken out of its inbox."""
    t = FileTransport(agent)
    got = t.fetch()
    t.acknowledge(got)
    return got


def reminders(agent):
    return [m for m in read(agent) if m.kind == "reminder"]


def quiet_for(sup, t0, minutes):
    sup._nudge_idle(now=t0)
    sup._nudge_idle(now=t0 + minutes * 60)


def test_whoever_spoke_last_on_an_open_task_is_reminded_once_the_team_is_quiet(team):
    td, tid, sup = team
    for a in AGENTS:
        read(a)
    channels.post(FileTransport("coder"), td, "thesis",
                  "@tpm @syseng Item 3 done. Item 2 in progress. Next: run least_squares.",
                  kind="status", task_id=tid)
    t0 = time.time()
    quiet_for(sup, t0, 9)
    assert reminders("coder") == [], "nine minutes is not quiet yet"
    sup._nudge_idle(now=t0 + 601)
    (got,) = reminders("coder")
    assert got.task_id == tid and "Next: run least_squares" in got.content
    assert "status, fyi and ack wake nobody" in got.content
    assert reminders("tpm") == [] and reminders("syseng") == []
    ev = [json.loads(l) for l in (td / "events.jsonl").read_text().splitlines()
          if '"idle_nudge"' in l]
    assert ev[-1]["agent"] == "coder" and ev[-1]["tasks"] == [tid]


def test_a_reminder_unread_is_not_sent_again(team):
    td, tid, sup = team
    channels.post(FileTransport("syseng"), td, "thesis", "@coder can you take the port?",
                  kind="status", task_id=tid)
    t0 = time.time()
    quiet_for(sup, t0, 11)
    for k in range(2, 6):                       # syseng never runs here
        sup._nudge_idle(now=t0 + k * 700)
    assert len(reminders("syseng")) == 1


def test_a_lone_agent_is_reminded_at_most_max_times_until_a_person_speaks(team):
    td, tid, sup = team
    t0 = time.time()
    post = channels.post(FileTransport("coder"), td, "thesis", "Still on item 2.",
                         kind="status", task_id=tid)
    got = 0
    for k in range(5):                          # coder answers each, with another status
        quiet_for(sup, t0 + k * 1000, 11)
        got += len(reminders("coder"))
        channels.post(FileTransport("coder"), td, "thesis", f"Still on item 2 ({k}).",
                      kind="status", task_id=tid, thread=post["id"])
    assert got == 3
    channels.post(FileTransport("user"), td, "thesis", "How is it going?", thread=post["id"])
    for a in AGENTS:
        read(a)
    channels.post(FileTransport("coder"), td, "thesis", "Item 2 is half done.",
                  kind="status", task_id=tid, thread=post["id"])
    quiet_for(sup, t0 + 9000, 11)
    assert len(reminders("coder")) == 1, "the operator's word makes it eligible again"


def test_nothing_is_sent_while_the_ball_is_with_a_person_or_the_task_is_settled(team):
    td, tid, sup = team
    channels.post(FileTransport("tpm"), td, "thesis", "@Claude which solver did you mean?",
                  kind="question", task_id=tid)
    t0 = time.time()
    quiet_for(sup, t0, 30)
    assert reminders("tpm") == []
    channels.post(FileTransport("coder"), td, "thesis", "@tpm all done.", kind="status",
                  task_id=tid)
    tasks.update(td, tid, "syseng", status="done")
    quiet_for(sup, t0 + 3000, 30)
    assert reminders("coder") == []


def test_a_roster_can_turn_it_off(team):
    td, tid, sup = team
    doc = json.loads((td / "roster.json").read_text())
    (td / "roster.json").write_text(json.dumps({**doc, "idle_nudge": False}))
    channels.post(FileTransport("coder"), td, "thesis", "Next: the fit.", kind="status",
                  task_id=tid)
    quiet_for(sup, time.time(), 60)
    assert reminders("coder") == []


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
