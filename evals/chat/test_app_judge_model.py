"""The judge model, set from the admin page as agents' models are.

Memory recall asks its judge several times a turn which memories apply and,
afterwards, whether they helped. On theseus that judge was Gemini 3.8 Flash,
named only in roster.json, at about fourteen times the price per token of
the DeepSeek Flash the operator wanted. Changing it meant editing the file
by hand. Now the admin page shows it and sets it.
"""
import json

import pytest

from ateam import actions, recall
from ateam.chat import people
from test_app_api import call, server, team  # noqa: F401  (fixtures)

OPENROUTER = {"judge_via": "openai", "judge": "google/gemini-3.8-flash",
              "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY"}


@pytest.fixture(autouse=True)
def book(tmp_path, monkeypatch):
    monkeypatch.setenv("ATEAM_PEOPLE", str(tmp_path / "config" / "people.json"))


def roster(td, **extra):
    doc = json.loads((td / "roster.json").read_text())
    doc.update(extra)
    (td / "roster.json").write_text(json.dumps(doc))
    return doc


def test_the_admin_page_shows_the_judge_and_sets_it_for_the_next_judgement(server):
    app, port, td, _ = server
    roster(td, memory_recall=OPENROUTER)
    shown = call(port, "GET", "/api/admin?team=demo", token=app.token)[1]["judge"]
    assert shown == {"on": True, "model": "google/gemini-3.8-flash", "default": "gemini-3.8-flash",
                     "via": "openai", "base_url": "https://openrouter.ai/api/v1"}
    status, got = call(port, "POST", "/api/judge",
                       {"team": "demo", "model": "~deepseek/deepseek-v4-flash-latest"}, token=app.token)
    assert status == 200 and got["model"] == "~deepseek/deepseek-v4-flash-latest"
    cfg = recall.config(td)
    assert cfg["judge"] == "~deepseek/deepseek-v4-flash-latest", "read on each use: no restart"
    assert {k: cfg[k] for k in ("judge_via", "base_url", "key_env")} == {
        k: OPENROUTER[k] for k in ("judge_via", "base_url", "key_env")}, "the rest is kept"
    got = call(port, "POST", "/api/judge", {"team": "demo", "model": ""}, token=app.token)[1]
    assert got["model"] is None and recall.config(td)["judge"] == "gemini-3.8-flash"


def test_a_person_link_cannot_set_it(server):
    app, port, td, _ = server
    roster(td, memory_recall=OPENROUTER)
    status, _ = call(port, "POST", "/api/judge", {"team": "demo", "model": "cheap"},
                     token=people.add("alice"))
    assert status in (400, 403)
    assert recall.config(td)["judge"] == "google/gemini-3.8-flash"


def test_with_recall_off_there_is_nothing_to_set(team, monkeypatch):
    _, td, _ = team
    assert actions.judge_model(td)["on"] is False
    with pytest.raises(actions.OperatorError, match="recall is off"):
        actions.set_judge_model(td, "cheap")


def test_recall_turned_on_with_true_keeps_its_defaults(team):
    _, td, _ = team
    roster(td, memory_recall=True)
    assert actions.set_judge_model(td, "cheap")["model"] == "cheap"
    actions.set_judge_model(td, "")
    assert json.loads((td / "roster.json").read_text())["memory_recall"] is True


def test_the_agy_judge_is_named_where_agy_reads_it(team):
    _, td, _ = team
    roster(td, memory_recall={"judge_via": "agy"})
    got = actions.set_judge_model(td, "gemini-3.8-flash-lite")
    assert got["default"] == recall.DEFAULTS["agy_model"]
    assert recall.config(td)["agy_model"] == "gemini-3.8-flash-lite"


def test_models_allowed_bounds_it_with_judge_only_models_allowed_too(team):
    _, td, _ = team
    roster(td, memory_recall=OPENROUTER,
           models={"allowed": ["flash"], "judge_only": ["tiny"]})
    with pytest.raises(actions.OperatorError, match="not in the roster's models.allowed"):
        actions.set_judge_model(td, "gemini-ultra")
    assert actions.set_judge_model(td, "tiny")["model"] == "tiny"


def test_an_agent_cannot_set_it(team, monkeypatch):
    _, td, _ = team
    roster(td, memory_recall=OPENROUTER)
    monkeypatch.setenv("ATEAM_AGENT", "coder")
    with pytest.raises(actions.OperatorError, match="operator"):
        actions.set_judge_model(td, "cheap")
