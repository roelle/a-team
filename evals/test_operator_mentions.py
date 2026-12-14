"""Talking about the operator is not talking to them.

Downstream's misfires (upstream ask #28): 80-90 channel posts in two months
named the operator by handle mid-text -- a quoted draft, a document's byline,
a person chip being described, an owner field quoted from a source, advice to
"start the post with @operator" -- and each one notified the operator and,
with operator_predictions.require, needed a prediction it should not have.
Their examples are below, with the handle as @matt.

A line quoted with ">" never mentions anyone. "operator_mention_position":
"leading_only" makes only the handles a post opens with mention the
operator, and "operator_mention_refuse" refuses a post that names them after
that, saying how to write it.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import channels, mcp_bus  # noqa: E402
from ateam.chat.server import mentions_me  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402

AGENTS = ["coder", "reviewer"]
EXAMPLES = [
    "@reviewer Proposed final reply:\n> @matt **Verdict:** the rate comes from our model ...",
    "Cut it to 1,100 words. Minor: author line 'team for @matt'.",
    "What was verified: title and subtitle styles, a 3-line header block, @matt person chip, date chip.",
    "Deliverable ready.\n> Action Item Note: 'Owner: @matt Globalize the overlap and extract from fault behavior.'",
    "Review: start the post with \"@matt\" so it reaches him.",
]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    roster(td)
    channels.create(td, "docs", AGENTS)
    return td


def roster(td, **extra):
    (td / "roster.json").write_text(json.dumps({
        "operator": {"name": "Matt", "handles": ["matt"]},
        "agents": [{"name": a} for a in AGENTS], **extra}))


def post(team, text, who="coder"):
    return mcp_bus._post_to_channel(FileTransport(who), {"channel": "docs", "content": text})


def mentions_user(team):
    return "user" in (Record(team).bus()[-1].get("mentions") or [])


def test_a_quoted_line_mentions_nobody(team):
    for text in (EXAMPLES[0], EXAMPLES[3]):
        assert post(team, text).startswith("[posted")
        assert not mentions_user(team)
    out = channels.post(FileTransport("reviewer"), team, "docs", "Quoting the ask:\n> @coder fix the build")
    assert out["woke"] == []
    # outside the quote, as before
    post(team, "@matt the draft is ready")
    assert mentions_user(team)


def test_leading_only_mentions_the_operator_only_where_a_post_opens(team):
    roster(team, operator_mention_position="leading_only")
    for text in EXAMPLES:
        post(team, text)
        assert not mentions_user(team), text
    for text in ("@matt the draft is ready", "@reviewer, @matt: both of you, please look"):
        post(team, text)
        assert mentions_user(team), text
    assert "reviewer" in Record(team).bus()[-1]["mentions"]       # agents still anywhere


def test_without_leading_only_a_mid_text_handle_still_mentions(team):
    post(team, EXAMPLES[2])
    assert mentions_user(team)


def test_leading_only_spares_a_prediction_the_post_did_not_need(team):
    roster(team, operator_mention_position="leading_only", operator_predictions={"require": True})
    assert post(team, EXAMPLES[1]).startswith("[posted")
    assert "pass predicted" in post(team, "@matt ready to ship")


def test_refuse_says_how_to_write_it(team):
    roster(team, operator_mention_position="leading_only", operator_mention_refuse=True)
    out = post(team, EXAMPLES[2])
    assert out.startswith("[refused") and "`@matt`" in out and "start the post with @matt" in out
    for text in ("@matt the draft is ready", "author line 'team for `@matt`'", EXAMPLES[0]):
        assert post(team, text).startswith("[posted"), text


def test_the_app_marks_the_same_posts(team):
    handles = {"matt", "user"}
    for text in EXAMPLES:
        m = {"from": "coder", "content": text}
        assert not mentions_me(m, handles, leading_only=True), text
    assert not mentions_me({"from": "coder", "content": EXAMPLES[0]}, handles)
    assert mentions_me({"from": "coder", "content": EXAMPLES[2]}, handles)
    assert mentions_me({"from": "coder", "content": "@matt, ready"}, handles, leading_only=True)
    # a mention recorded before quotes were left out is not believed
    assert not mentions_me({"from": "coder", "content": EXAMPLES[0], "mentions": ["user"]}, handles)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
