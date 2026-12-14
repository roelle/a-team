"""The brief must carry the rules that real failures showed it was missing.

Each section below was added after a failure the brief did not prevent, and the
failure is cited in the comment above the section in persona.py. The tests here
assert the rule is *present in the assembled brief* -- the thing a unit test can
actually check.

What these tests cannot do is prove the behaviour changed: whether an agent now
names its commit, stops patching one case at a time, or replies in the thread is
measured on the next record (count of stale-commit corrections, rounds per
finding, mis-threaded reposts), not by a string assertion. A green run here says
the brief says the rule; it does not say the rule was followed.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import persona  # noqa: E402


def _brief(agent="coder", principal=False):
    agents = [{"name": "coder", "role": "implements"},
              {"name": "qa", "role": "reviews"}]
    return persona.brief(agent, agents, principal=principal)


# --- G1: a result names the commit, command and environment it measured -----

def test_the_brief_says_a_result_names_its_commit_and_command():
    text = _brief()
    assert "records the commit it" in text
    assert "the exact command" in text


def test_the_brief_says_a_result_names_the_relevant_environment():
    """The audit's evidence was an empty-vs-unset-key split: 10 vs 2 failures."""
    text = _brief()
    assert "relevant non-secret environment" in text
    assert "env -u GEMINI_API_KEY" in text


def test_the_brief_allows_a_pinned_baseline_but_stales_a_moved_target():
    text = _brief()
    assert "pinned baseline" in text
    assert "is stale" in text
    assert "re-run it" in text


# --- G2: repeated rejection on one axis is a design signal ------------------

def test_the_brief_says_a_second_rejection_on_one_axis_is_a_signal():
    text = _brief()
    assert "second rejection on the same axis is a signal" in text


def test_the_brief_says_to_send_the_whole_boundary_or_escalate():
    text = _brief()
    assert "send the whole set in one round" in text
    assert "escalate it" in text


# --- G3: a document about code is written after opening the code ------------

def test_the_brief_tells_a_doc_author_to_open_the_code():
    text = _brief()
    assert "open\nthe code before you describe it" in text


def test_the_brief_says_to_state_inference_as_inference():
    text = _brief()
    assert "State\ninference as inference" in text


# --- G5: reply where you were asked ----------------------------------------

def test_the_brief_says_to_reply_in_the_thread_you_were_asked_in():
    text = _brief()
    assert "Reply where you were asked" in text
    assert "not in a direct message" in text


def test_the_brief_says_a_mis_landed_post_gets_one_correction_not_a_repost():
    text = _brief()
    assert "never post it again" in text


def test_a_principal_gets_the_threading_rule_too():
    """The audit's principal incident was a manager answering by DM, not thread.

    TEAMWORK and PRINCIPAL are alternatives, so a threading rule that lived only
    in TEAMWORK was invisible to a principal. It is its own section now.
    """
    text = _brief(agent="manager", principal=True)
    assert "Reply where you were asked" in text
    assert "never post it again" in text


# --- the new sections are part of the brief's contract ----------------------

def test_the_new_sections_are_overridable():
    """A team may replace any section of the brief with its own text."""
    assert "result_provenance" in persona.OVERRIDABLE
    assert "repeated_rejection" in persona.OVERRIDABLE
    assert "threading" in persona.OVERRIDABLE


def test_a_principal_gets_the_new_sections_too():
    """The rules are not teammate-only: the gate measures and reports as well."""
    text = _brief(agent="manager", principal=True)
    assert "records the commit it" in text
    assert "second rejection on the same axis is a signal" in text


def test_a_team_can_override_the_new_sections(tmp_path):
    """The override mechanism reaches the new sections, not just the old ones."""
    team = tmp_path / "team"
    (team / "persona").mkdir(parents=True)
    (team / "persona" / "result_provenance.md").write_text(
        "## Our own rule\nName the SHA.\n", encoding="utf-8")
    text = persona.brief("coder", [{"name": "coder", "role": "implements"}],
                         team_dir=team)
    assert "## Our own rule" in text
    assert "records the commit it" not in text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
