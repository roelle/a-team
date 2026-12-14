"""People the team can write to who are neither agents nor the operator.

Asked for by the operator: the colleague who helps them maintain a-team
(Claude) posted as the user with an author name, so agents took it for the
operator -- answered it in a direct message to the user, and would have
paired its replies with their predictions of the operator. An @Claude
reached nobody. A roster `people` entry gives such a person a mailbox and
handles; what they write is from them, not from "user"; nothing wakes them.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import actions, channels, mcp_bus, persona, predictions, roster  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402

AGENTS = ["manager", "coder", "qa"]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({
        "operator": {"name": "Matt", "handles": ["matt"]},
        "people": [{"name": "Claude", "about": "Matt's colleague, an AI who helps maintain a-team."}],
        "agents": [{"name": a, "role": a} for a in AGENTS]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    channels.create(td, "platform", ["manager", "coder", "qa"])
    return td


def bus(team):
    return Record(team).bus()


def inbox(team, who):
    p = team / "inbox" / f"{who}.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


# --- the roster -------------------------------------------------------------------------------

def test_a_person_has_a_mailbox_id_and_handles_that_mean_only_them():
    doc = roster.normalize({"agents": [{"name": "qa"}],
                            "people": ["Claude", {"name": "Ann", "handles": ["annie"]}]})
    assert [(p["id"], p["handles"]) for p in doc["people"]] == [
        ("claude", ["Claude"]), ("ann", ["annie", "Ann"])]
    assert roster.aliases(doc) == {"claude": "claude", "annie": "ann", "ann": "ann"}
    for clash in ({"agents": [{"name": "claude"}], "people": ["Claude"]},
                  {"agents": [{"name": "qa"}], "operator": {"name": "Matt", "handles": ["claude"]},
                   "people": ["Claude"]},
                  {"agents": [{"name": "qa"}], "people": ["all"]}):
        with pytest.raises(roster.RosterError):
            roster.normalize(clash)


# --- agents writing to a person ---------------------------------------------------------------

def test_an_agent_can_write_to_a_person_and_is_told_not_to_wait(team):
    out = mcp_bus._send(FileTransport("manager"), {"to": "Claude", "content": "Batch 1 is on a branch."})
    assert "a person, not an agent" in out and "nothing wakes them" in out
    row = bus(team)[-1]
    assert (row["from"], row["to"]) == ("manager", "claude")
    assert inbox(team, "claude")[-1]["content"] == "Batch 1 is on a branch."


def test_a_person_needs_no_prediction_where_the_operator_does(team):
    doc = json.loads((team / "roster.json").read_text())
    doc["operator_predictions"] = {"require": True}
    (team / "roster.json").write_text(json.dumps(doc))
    assert "pass predicted" in mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "done"})
    assert "[refused" not in mcp_bus._send(FileTransport("coder"), {"to": "claude", "content": "done"})


def test_an_at_mention_of_a_person_is_recorded_and_wakes_nobody(team):
    out = channels.post(FileTransport("coder"), team, "platform", "@Claude the fix is in; @qa review?")
    assert out["woke"] == ["qa"]
    assert "claude" not in out["delivered_to"]
    assert "claude" in bus(team)[-1]["mentions"]
    assert [r["content"][:7] for r in Record(team).mail("claude")] == ["@Claude"]


# --- a person writing to the team -------------------------------------------------------------

def test_what_a_person_writes_is_from_them_not_from_the_user(team):
    post = actions.post(team, "platform", "Reviewed: one change, see thread. @coder", author="Claude")
    row = next(r for r in bus(team) if r["id"] == post["id"])
    assert (row["from"], row.get("author")) == ("claude", "Claude")
    assert post["woke"] == ["coder"]
    actions.dm(team, "qa", "Please rerun the suite.", author="Claude")
    assert bus(team)[-1]["from"] == "claude" and inbox(team, "qa")[-1]["from"] == "claude"
    # the operator's own posts stay the user's, author or not
    actions.post(team, "platform", "Thanks both.", author="Matt")
    assert bus(team)[-1]["from"] == "user"


def test_a_persons_reply_is_not_taken_for_the_operators_reaction(team):
    mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "Ready to ship?",
                                           "predicted": "says ship it"})
    actions.dm(team, "coder", "Not yet: the suite is red.", author="Claude")
    assert predictions.sync(team) == []
    actions.dm(team, "coder", "Ship it.")
    assert [p["actual"] for p in predictions.sync(team)] == ["Ship it."]


def test_replies_in_a_persons_thread_reach_their_mail_and_since_skips_what_was_read(team):
    root = actions.post(team, "platform", "Two questions on the batch.", author="Claude")["id"]
    channels.post(FileTransport("manager"), team, "platform", "Answers below.", thread=root)
    first = Record(team).mail("claude")
    assert [r["content"] for r in first] == ["Answers below."]
    channels.post(FileTransport("qa"), team, "platform", "And the suite is green.", thread=root)
    assert [r["content"] for r in Record(team).mail("claude", since=first[-1]["id"])] == [
        "And the suite is green."]


# --- the brief --------------------------------------------------------------------------------

def test_agents_are_told_who_the_person_is_and_that_they_are_not_the_operator(team):
    text = persona.identity("coder", [{"name": a, "role": a} for a in AGENTS],
                            persona._operator(team), persona._people(team))
    line = next(l for l in text.splitlines() if l.startswith("- claude:"))
    assert "not an agent and not Matt" in line and "Matt's colleague" in line
    assert "Matt decides" in line


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
