"""Agents predict how the operator will react, and learn from how they did.

A downstream team kept this by hand -- a principle, a log, a weekly hit rate
-- and asked for it as a feature: a message to the operator carries a
one-line predicted reaction; the operator's reply in that thread is paired
with it; someone other than the author marks it hit or miss; --report shows
each agent's rate; a miss becomes a lesson. The operator: the team should be
able to learn to write like them, and several models should help it get
there -- here, a judge model other than the author marks the guesses.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import channels, mcp_bus, predictions, recall  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["manager", "coder", "qa"]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({
        "operator": {"name": "Matt", "handles": ["roellem"]},
        "agents": [{"name": a} for a in AGENTS]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    channels.create(td, "billing", ["coder", "qa"])
    return td


def roster(team, **cfg):
    doc = json.loads((team / "roster.json").read_text())
    doc["operator_predictions"] = cfg
    (team / "roster.json").write_text(json.dumps(doc))


def tell_operator(text, predicted=None, agent="coder", **extra):
    args = {"to": "user", "content": text, **extra}
    if predicted:
        args["predicted"] = predicted
    return mcp_bus._send(FileTransport(agent), args)


def last(team, who):
    return [m for m in Record(team).bus() if m.get("from") == who][-1]


# --- the prediction travels with the message --------------------------------------------------

def test_a_prediction_is_kept_with_the_message_and_not_shown_in_it(team):
    tell_operator("The migration is ready; it needs 20 minutes of downtime.",
                  "asks to schedule it after hours")
    row = last(team, "coder")
    assert row["predicted"] == "asks to schedule it after hours"
    shown = load_transport("user").peek()[-1]
    assert "after hours" not in shown.render()


def test_a_team_that_requires_it_refuses_a_message_to_the_operator_without_one(team):
    roster(team, require=True)
    assert "pass predicted" in tell_operator("done")
    assert "pass predicted" in mcp_bus._post_to_channel(
        FileTransport("coder"), {"channel": "billing", "content": "@roellem the fix is in"})
    assert "[posted" in mcp_bus._post_to_channel(            # not to the operator
        FileTransport("coder"), {"channel": "billing", "content": "@qa please review"})
    assert "[refused" not in tell_operator("done", "says ship it")
    out = mcp_bus._post_to_channel(FileTransport("coder"), {
        "channel": "billing", "content": "@roellem the fix is in", "predicted": "asks for the test"})
    assert out.startswith("[posted") and last(team, "coder")["predicted"] == "asks for the test"


# --- pairing with the reaction ------------------------------------------------------------------

def test_the_operators_next_direct_message_or_thread_reply_is_the_reaction(team):
    tell_operator("Plan: dedupe invoices, then rerun Q3.", "approves")
    dm = last(team, "coder")["id"]
    out = mcp_bus._post_to_channel(FileTransport("qa"), {
        "channel": "billing", "content": "@roellem rerun done", "predicted": "asks for the delta"})
    post = last(team, "qa")["id"]
    channels.post(load_transport("user"), team, "billing", "unrelated note")   # not in the thread
    channels.post(load_transport("user"), team, "billing", "what changed vs before?", thread=post)
    load_transport("user").send("coder", "yes, go ahead")
    new = predictions.sync(team)
    got = {p["msg_id"]: p["actual"] for p in new}
    assert got == {dm: "yes, go ahead", post: "what changed vs before?"}
    assert predictions.sync(team) == []                               # once each


def test_asking_again_before_the_reply_gives_it_to_the_newer_prediction(team):
    tell_operator("Option A or B?", "picks A")
    first = last(team, "coder")["id"]
    tell_operator("Actually, A is blocked; B?", "agrees to B")
    second = last(team, "coder")["id"]
    load_transport("user").send("coder", "B is fine")
    assert [p["msg_id"] for p in predictions.sync(team)] == [second]
    assert first not in predictions.state(team)


# --- marking --------------------------------------------------------------------------------------

def test_someone_other_than_the_author_marks_it(team):
    tell_operator("Ready to ship.", "says ship it")
    load_transport("user").send("coder", "not until qa signs off")
    mid = predictions.sync(team)[0]["msg_id"]
    assert "own prediction" in mcp_bus._mark_prediction(
        FileTransport("coder"), {"msg_id": mid, "verdict": "hit"})
    assert "no reaction is recorded" in mcp_bus._mark_prediction(
        FileTransport("qa"), {"msg_id": "nope", "verdict": "hit"})
    assert mcp_bus._mark_prediction(FileTransport("qa"), {
        "msg_id": mid, "verdict": "miss", "why": "they wanted a review first"}) == \
        f"[marked {mid} a miss]"
    assert predictions.state(team)[mid]["verdict"] == "miss"


class Judge:
    available = True

    def __init__(self, verdict):
        self.verdict, self.prompts = verdict, []

    def ask(self, prompt):
        self.prompts.append(prompt)
        return {"verdict": self.verdict, "why": "they asked about cost, as predicted"}


def test_a_judge_model_marks_and_a_reviewer_is_asked_when_there_is_none(team, monkeypatch):
    judge = Judge("hit")
    monkeypatch.setattr(recall, "backend_for", lambda cfg: judge)
    roster(team, judge="other-vendor-model")
    tell_operator("New vendor is 30% cheaper.", "asks what it costs to switch")
    load_transport("user").send("coder", "what does switching cost us?")
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        done = sup._maybe_predictions(force=True)
        assert done["paired"] == 1 and done["judged"] == 1
        mid = last(team, "coder")["id"]
        assert predictions.state(team)[mid]["by"] == "judge:other-vendor-model"
        assert "asks what it costs to switch" in judge.prompts[0]

        roster(team, reviewer="qa")
        tell_operator("Second vendor too?", "says no")
        load_transport("user").send("coder", "no, one is enough")
        done = sup._maybe_predictions(force=True)
        assert done["asked"] == ["qa"]
        ask = [m for m in load_transport("qa").peek() if m.kind == "review"][-1]
        assert ask.sender == "supervisor" and "mark_prediction" in ask.content
    finally:
        sup.close()


def test_a_miss_goes_back_to_its_author_as_a_lesson_once(team):
    tell_operator("I rewrote the intro.", "likes it")
    load_transport("user").send("coder", "too long; lead with the result")
    mid = predictions.sync(team)[0]["msg_id"]
    predictions.mark(team, mid, "miss", "qa", "they want the result first")
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        assert sup._maybe_predictions(force=True)["lessons"] == 1
        assert sup._maybe_predictions(force=True)["lessons"] == 0
    finally:
        sup.close()
    lesson = [m for m in load_transport("coder").peek() if m.kind == "review"][-1]
    assert "lead with the result" in lesson.content and "save_memory" in lesson.content


# --- the numbers ----------------------------------------------------------------------------------

def test_the_report_shows_each_agents_hit_rate(team):
    for i, verdict in enumerate(("hit", "hit", "miss")):
        tell_operator(f"update {i}", "fine")
        load_transport("user").send("coder", f"ok {i}")
        mid = predictions.sync(team)[0]["msg_id"]
        predictions.mark(team, mid, verdict, "qa")
    tell_operator("one more", "fine")                                 # not answered yet
    rep = predictions.report(team)
    assert rep["coder"] == {"predicted": 4, "answered": 3, "marked": 3, "hits": 2,
                            "misses": 1, "rate": 0.667}
    text = predictions.format_report(rep)
    assert "coder" in text and "67%" in text and "3 answered of 4 predicted" in text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
