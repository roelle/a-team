"""Model choice follows what the runner offers (downstream ask #18).

Downstream's host stopped listing a model an agent was set to, and every
turn on it failed until someone noticed; their adapter (~280 lines) watched
listings, bounded the models the operator could pick, and warned when an
override was about to lapse. Here: an agent whose model the runner no longer
lists runs on the first of its fallback_models it does list, the manager
hears about it once, the roster's models.allowed and models.judge_only bound
an override, and an override about to expire, or expired, is said once.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import models  # noqa: E402
from ateam import runner as runner_lib  # noqa: E402
from ateam.runner_host import HostRunner  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402

AGENTS = ["tpm", "coder"]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (tmp_path / "signals").mkdir()
    config = {"start": ["true"], "deliver": ["true"], "signal_dir": str(tmp_path / "signals"),
              "models": ["fast", "strong"]}
    (td / "roster.json").write_text(json.dumps({
        "supervisor": {"runner": "ateam.runner_host:HostRunner", "runner_config": config},
        "models": {"allowed": ["fast", "strong", "gone"], "judge_only": ["cheap-judge"]},
        "agents": [{"name": "tpm", "role": "manages", "is_principal": True, "model": "fast"},
                   {"name": "coder", "role": "builds", "model": "gone",
                    "fallback_models": ["also-gone", "strong"]}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_MODEL_CHECK", "1")              # the suite turns listing off
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    runner_lib._MODEL_CACHE.clear()
    return td, config


def test_an_unlisted_model_runs_on_the_first_listed_fallback(team):
    td, config = team
    r = HostRunner(config)
    assert r.resolved_model("coder", "gone")[0] == "strong"
    assert r.resolved_model("tpm", "fast")[0] == "fast"          # listed: unchanged


def test_the_manager_hears_once_and_again_only_if_it_comes_back_and_goes(team):
    td, config = team
    sup = Supervisor(AGENTS, HostRunner(config), quiet=True)
    try:
        sup._model_choice_alerts()
        sup._model_choice_alerts()
        notes = [m for m in load_transport("tpm").peek() if m.sender == "supervisor"]
        assert len(notes) == 1
        assert "coder is set to gone" in notes[0].content and "runs on strong" in notes[0].content
        config["models"] = ["fast", "strong", "gone"]           # listed again
        doc = json.loads((td / "roster.json").read_text())
        doc["supervisor"]["runner_config"] = config
        (td / "roster.json").write_text(json.dumps(doc))
        runner_lib._MODEL_CACHE.clear()
        sup._model_choice_alerts()
        config["models"] = ["fast", "strong"]
        doc["supervisor"]["runner_config"] = config
        (td / "roster.json").write_text(json.dumps(doc))
        runner_lib._MODEL_CACHE.clear()
        sup._model_choice_alerts()
        notes = [m for m in load_transport("tpm").peek() if m.sender == "supervisor"]
        assert len(notes) == 2
    finally:
        sup.close()


def test_the_roster_bounds_an_override(team):
    td, _ = team
    with pytest.raises(models.ModelError, match="models.allowed"):
        models.set_model(td, "coder", "other", by="Matt", check=False)
    with pytest.raises(models.ModelError, match="judge-only"):
        models.set_model(td, "coder", "cheap-judge", by="Matt", check=False)
    assert models.set_model(td, "coder", "strong", by="Matt")["model"] == "strong"


def test_an_override_about_to_expire_and_expired_are_each_said_once(team):
    td, _ = team
    now = time.time()
    models.set_model(td, "coder", "strong", until="6h", by="Matt", now=now)
    soon = models.model_alerts(td, now=now)
    assert [a["kind"] for a in soon] == ["expiring"]
    assert models.model_alerts(td, now=now + 60) == []
    later = models.model_alerts(td, now=now + 7 * 3600)
    assert [a["kind"] for a in later] == ["expired"]
    assert models.model_alerts(td, now=now + 8 * 3600) == []


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
