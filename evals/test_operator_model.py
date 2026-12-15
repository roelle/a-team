"""The team's model of the operator: drafts scored, corrections kept apart.

Downstream ask #24. Acceptance: a draft to the operator gets a score row
next to its prediction, and the operator's correction is stored apart from
what they write in conversation.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import actions, channels, mcp_bus, predictions  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    sim = tmp_path / "sim.py"
    sim.write_text("import json, sys\nd = json.load(sys.stdin)\n"
                   "s = 0.2 if 'jargon' in d['message'] else 0.9\n"
                   "print(json.dumps({'score': s, 'note': 'he wants plain words' if s < 0.5 else ''}))\n")
    (td / "roster.json").write_text(json.dumps({
        "operator": {"name": "Matt", "handles": ["matt"]},
        "operator_model": {"command": [sys.executable, str(sim)], "hold_below": 0.4},
        "agents": [{"name": "coder"}, {"name": "qa"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    channels.create(td, "work", ["coder", "qa"])
    return td, tmp_path


def scored(td):
    return [r for r in predictions.rows(td) if r.get("event") == "scored"]


def last(td, who):
    return [m for m in Record(td).bus() if m.get("from") == who][-1]


def test_a_draft_to_the_operator_gets_a_score_row_next_to_its_prediction(team):
    td, _ = team
    out = mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "The fix is in.",
                                                 "predicted": "says thanks"})
    assert "queued for the user" in out
    msg = last(td, "coder")
    (row,) = scored(td)
    assert row["msg_id"] == msg["id"] and row["score"] == 0.9 and msg["predicted"] == "says thanks"
    mcp_bus._post_to_channel(FileTransport("qa"), {"channel": "work", "content": "@matt reviewed it"})
    assert scored(td)[-1]["msg_id"] == last(td, "qa")["id"]
    mcp_bus._post_to_channel(FileTransport("qa"), {"channel": "work", "content": "@coder ok"})
    assert len(scored(td)) == 2                                  # not to the operator


def test_a_low_score_holds_the_draft_once(team):
    td, _ = team
    first = mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "Refactored the jargon layer."})
    assert first.startswith("[held:") and "0.20" in first and "plain words" in first
    assert not [m for m in Record(td).bus() if m.get("from") == "coder"]
    again = mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "Refactored the jargon layer."})
    assert "queued for the user" in again and scored(td)[-1]["score"] == 0.2


def test_a_broken_model_lets_the_message_out_unscored(team):
    td, tmp = team
    doc = json.loads((td / "roster.json").read_text())
    doc["operator_model"]["command"] = [sys.executable, "-c", "import sys; sys.exit(2)"]
    (td / "roster.json").write_text(json.dumps(doc))
    assert "queued" in mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "done"})
    assert scored(td) == []
    assert '"validator_error"' in (td / "events.jsonl").read_text()


def test_a_correction_is_kept_apart_from_what_the_operator_writes(team):
    td, _ = team
    mcp_bus._send(FileTransport("coder"), {"to": "user", "content": "Shipped v2 with the refactor."})
    mid = last(td, "coder")["id"]
    row = actions.record_feedback(td, mid, correction="Lead with what changed for me.",
                                  stated_reason="I don't care about the refactor")
    assert row["event"] == "feedback" and row["author"] == "coder"
    assert predictions.feedback(td)[0]["stated_reason"] == "I don't care about the refactor"
    assert predictions.sync(td) == []                            # not a conversation reply
    with pytest.raises(actions.OperatorError):
        actions.record_feedback(td, mid)                         # says nothing
    actions.dm(td, "coder", "noted")
    with pytest.raises(actions.OperatorError, match="agent's message"):
        actions.record_feedback(td, last(td, "user")["id"], stated_reason="x")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
