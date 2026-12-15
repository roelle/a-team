"""Digest membership (downstream ask #32).

Acceptance: a member on a digest gets no per-post copies, one digest per
period, and mentions at once.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import actions, channels  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["coder", "qa", "lead"]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [{"name": a} for a in AGENTS]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    channels.create(td, "builds", AGENTS)
    return td


def inbox(who):
    return load_transport(who).peek()


def test_a_digest_member_gets_no_copies_but_its_mentions_at_once(team):
    actions.set_digest(team, "builds", "lead", "daily")
    channels.post(FileTransport("coder"), team, "builds", "build 41 green")
    channels.post(FileTransport("qa"), team, "builds", "build 42 red, looking")
    assert inbox("lead") == [] and len(inbox("coder")) == 1     # qa's post reached coder
    channels.post(FileTransport("qa"), team, "builds", "@lead 42 needs a decision")
    assert [m.content for m in inbox("lead")] == ["@lead 42 needs a decision"]


def test_one_digest_per_period(team, monkeypatch):
    actions.set_digest(team, "builds", "lead", "daily")
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        assert sup._channel_digests(force=True) == 0              # the period starts
        state = json.loads((team / "digests.json").read_text())
        state["builds|lead"] -= 25 * 3600                          # a day and more ago
        (team / "digests.json").write_text(json.dumps(state))
        channels.post(FileTransport("coder"), team, "builds", "build 41 green")
        root = channels.post(FileTransport("qa"), team, "builds", "build 42 red")["id"]
        channels.post(FileTransport("coder"), team, "builds", "fixed", thread=root)
        assert sup._channel_digests(force=True) == 1
        assert sup._channel_digests(force=True) == 0              # not again this period
    finally:
        sup.close()
    (digest,) = [m for m in inbox("lead") if m.sender == "supervisor"]
    assert "Digest of #builds" in digest.content and "3 posts in 2 threads" in digest.content
    assert "2 new, from coder, qa: build 42 red" in digest.content
    assert digest.kind == "fyi"                                   # read at its next wake


def test_every_post_again_and_bad_periods_refused(team):
    actions.set_digest(team, "builds", "lead", "weekly")
    actions.set_digest(team, "builds", "lead", None)
    channels.post(FileTransport("coder"), team, "builds", "hello")
    assert len(inbox("lead")) == 1
    with pytest.raises(actions.OperatorError):
        actions.set_digest(team, "builds", "lead", "hourly")
    with pytest.raises(actions.OperatorError):
        actions.set_digest(team, "builds", "nobody", "daily")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
