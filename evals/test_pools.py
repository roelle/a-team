"""Models that share a quota. Downstream: "Can we see shared quota remaining
and how often each pool runs out, keep priority work moving through automatic
switches, and return to preferred models when the quota resets?" and "it needs
to be configurable with pools ... New models come in. M models. N pools."
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import actions, pools, quota, tasks  # noqa: E402
from ateam import runner as runner_lib  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.runner import Runner  # noqa: E402
from ateam.runner_mixed import MixedRunner  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402

POOLS = {"preferred": {"models": ["astra*"], "window": "20h"}, "neon": {"models": ["neon*"]}}
QUOTA = "[error: you have reached your usage limit]"
AGY = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
    {"name": "Gemini Models", "description": "Models within this group: Gemini Neon, Gemini Carbon",
     "buckets": [{"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.9, "reset_time": "2099-01-01T00:00:00Z"},
                 {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.2, "reset_time": "2099-01-01T00:00:00Z"}]},
    {"name": "Claude and GPT models", "description": "Models within this group: Claude Opus 5.5",
     "buckets": [{"id": "3p-5h", "window": "5h", "remaining_fraction": 1}, {"id": "odd", "window": "5h"}]}]}}}


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.setenv("ATEAM_MODEL_CHECK", "0")
    roster(td)
    return td


def roster(td, pools_=POOLS, **extra):
    doc = {"agents": [{"name": "coder", "role": "builds", "model": "astra-1"},
                      {"name": "lead", "role": "leads", "model": "astra-2"}],
           "model_pools": pools_, "fallback_models": ["neon-1", "flash"], **extra}
    (td / "roster.json").write_text(json.dumps(doc))
    return doc


def events(td, pool="preferred"):
    return [r["event"] for r in pools.history(td) if r["pool"] == pool]


class Fleet(Runner):
    label = "fleet"

    def __init__(self, *a, full=(), error=QUOTA, **k):
        super().__init__(*a, **k)
        self.full, self.error, self.log = set(full), error, []

    def wake(self, agent, message):
        m, _ = self.resolved_model(agent, {"coder": "astra-1", "lead": "astra-2"}[agent])
        self.log.append((agent, m))
        return self.error if m in self.full else "ok"


# --- the config -------------------------------------------------------------------------

def test_a_new_model_joins_its_pool_by_its_name(team):
    cfg = pools.config(team)
    assert pools.of(cfg, "astra-9-preview") == ["preferred"] and pools.of(cfg, "ASTRA-1") == ["preferred"]
    assert pools.of(cfg, "flash") == [] and cfg["preferred"]["window"] == 20 * 3600


@pytest.mark.parametrize("bad,why", [
    ({"p": {"models": []}}, "names no models"), ({"p": {"models": ["a"], "window": "soon"}}, "window"),
    ({"p": {"models": ["a"], "reserve": 25}}, "fraction"), ({"p": {"models": ["a"], "out_patterns": ["("]}}, "out_patterns"),
    (["a"], "is an object")])
def test_a_pool_written_wrong_is_refused_and_stops_no_turn(team, bad, why):
    with pytest.raises(pools.PoolError, match=why):
        pools.check(bad)
    with pytest.raises(actions.OperatorError, match=why):
        actions.set_pools(team, bad)
    roster(team, bad)
    assert pools.config(team) == {} and Fleet({}).wake("coder", "go") == "ok"


# --- running out and coming back ----------------------------------------------------------

def test_one_refusal_moves_every_agent_off_the_whole_pool(team):
    r = Fleet({}, full=("astra-1", "astra-2"))
    assert r.wake("coder", "go") == QUOTA and r.cool_down("coder", QUOTA)
    r.wake("coder", "go"), r.wake("lead", "go")
    assert r.log[1:] == [("coder", "neon-1"), ("lead", "neon-1")], "astra-2 shares the pool: it is not tried"
    assert Record(team).models()["lead"]["quota"]["cooling_until"]
    assert events(team) == ["out"]


def test_a_refusal_that_says_when_is_believed(team):
    now = time.time()
    until = pools.refused(team, "astra-1", "usage limit reached. Your quota resets in 3h 20m", now)
    assert abs(until - now - 12000) < 2
    assert pools.blocked(team, "astra-2", now=now + 11000) and not pools.blocked(team, "astra-2", now=now + 12001)
    pools.tick(team, now + 12001)
    assert events(team)[-1] == "back"


def test_with_no_time_given_it_is_tried_again_with_a_growing_wait(team):
    now, waits = time.time(), []
    for _ in range(5):
        until = pools.refused(team, "astra-1", QUOTA, now)
        waits.append(round((until - now) / 60))
        assert pools.refused(team, "astra-2", QUOTA, now + 5) == pytest.approx(until, abs=1), "one refusal, seen twice"
        pools.tick(team, until + 1)
        now = until + 1
    assert waits == [10, 20, 40, 60, 60]
    assert events(team).count("out") == 1, "still the same time it ran out"
    pools.ran(team, "astra-2", started=now)
    assert events(team)[-1] == "back" and not pools.blocked(team, "astra-1", now=now)


def test_a_turn_that_began_before_the_refusal_does_not_bring_the_pool_back(team):
    pools.refused(team, "astra-1", QUOTA)
    pools.ran(team, "astra-2", started=time.time() - 60)
    assert pools.blocked(team, "astra-1")


@pytest.mark.parametrize("text,out", [
    ("429 Too Many Requests: rate limit", False), ("Rate limit exceeded, retry", False), ("503 overloaded", False),
    ("exceeded your current rate limit", False), ("context length limit is 200000", False),
    ("429 RESOURCE_EXHAUSTED", False),
    ("third-party quota reached", True), ("You exceeded your current quota, please check", True),
    ("Quota has been exhausted for astra", True), ("You've hit your usage limit", True),
    ("error (insufficient_quota)", True), ("usageLimitExceeded: x", True), ("out of quota", True)])
def test_a_quota_is_told_from_a_rate_limit(team, text, out):
    assert pools.says_out(text) is out
    assert bool(pools.refused(team, "astra-1", text)) is out


def test_a_short_wait_is_a_rate_limit_whatever_it_is_called(team):
    r = Fleet({}, full=("astra-1",))
    r.wake("coder", "go")
    assert r.cool_down("coder", "429 RESOURCE_EXHAUSTED: exceeded your current quota. retryDelay: \"34s\"")
    assert events(team) == [] and quota.cooling(team, "astra-1") - time.time() < 40
    assert not pools.blocked(team, "astra-2")


def test_a_runtime_can_have_its_own_words_for_it(team):
    roster(team, {"preferred": {"models": ["astra*"], "out_patterns": ["tank is dry"]}})
    assert pools.refused(team, "astra-1", "the tank is dry") and not pools.says_out("the tank is dry")


@pytest.mark.parametrize("text,secs", [
    ("try again in 5 days 3 hours", 442800), ("Please retry after 1200 seconds", 1200), ("resets in 2h", 7200),
    ("retry-after: 900", 900), ("nothing here", None), ("resets in 400 days", None)])
def test_the_wait_is_read_from_the_error(text, secs):
    at = pools.reset_in(text, 1000.0)
    assert at == (None if secs is None else 1000.0 + secs)


def test_a_reset_given_as_a_time(team):
    assert pools.reset_in("quota resets at 2026-12-24T05:00:00Z", 1798000000.0) == 1798088400.0
    assert pools.reset_in('"resetsAt": 1798003600', 1798000000.0) == 1798003600.0


# --- readings -----------------------------------------------------------------------------

def test_an_empty_reading_takes_the_pool_out_before_a_turn_is_lost(team):
    later = time.time() + 5000
    quota.note(team, "fleet", "astra-1", "day", remaining=0.0, resets_at=later)
    pools.tick(team)
    r = Fleet({})
    r.wake("lead", "go")
    assert r.log == [("lead", "neon-1")] and events(team) == ["watching", "out"]
    quota.note(team, "fleet", "astra-1", "day", remaining=1.0, resets_at=later + 72000)
    pools.tick(team, time.time() + 1)
    assert events(team)[-1] == "back" and Fleet({}).resolved_model("lead", "astra-2")[0] == "astra-2"


def test_a_reading_of_another_limit_does_not_undo_a_refusal(team):
    quota.note(team, "fleet", "astra-1", "week", remaining=0.6, resets_at=time.time() + 90000)
    pools.refused(team, "astra-1", QUOTA)
    quota.note(team, "fleet", "astra-1", "week", remaining=0.6, resets_at=time.time() + 90000)
    pools.tick(team, time.time() + 5)
    assert events(team)[-1] == "out" and pools.blocked(team, "astra-1")


def test_agys_usage_is_read_by_the_names_it_gives_models(team):
    listed = [{"id": "gemini-4-neon-high", "label": "Gemini Neon (High)"}, {"id": "claude-opus-5-5", "label": "Claude Opus 5.5"},
              {"id": "gemini-4-carbon", "label": "Gemini Carbon"}]
    got = {x["window"]: x for x in quota.parse(AGY, listed)}
    assert set(got) == {"gemini-weekly", "gemini-5h", "3p-5h"}, "a bucket with no figure is left out"
    assert got["gemini-5h"]["models"] == ["gemini-4-neon-high", "gemini-4-carbon"]
    assert got["3p-5h"]["models"] == ["claude-opus-5-5"]


def test_the_supervisors_poll_records_what_a_command_prints(team, monkeypatch):
    out = team / "usage.json"
    out.write_text(json.dumps({"limits": [{"window": "day", "used": 0.7, "models": ["astra*"]}, {"window": "bad"}, 3]}))
    roster(team, quota={"command": [sys.executable, "-c", f"print(open({str(out)!r}).read())"], "every": 60})
    assert quota.command(team)[1] == 60 and quota.poll(team, Fleet({})) == 1
    p = pools.status(team)["pools"][0]
    assert p["remaining"] == pytest.approx(0.3) and p["limit"] == "day"
    assert quota.for_model(team, "astra-2")["remaining"] == pytest.approx(0.3)
    assert quota.for_model(team, "neon-1") == {}
    roster(team, quota={"command": ["/nonexistent/usage"]})
    assert quota.poll(team, Fleet({})) is None


def test_a_pool_can_name_its_limit(team):
    roster(team, {"preferred": {"models": ["astra*"], "limits": ["3p-5h"]}})
    for x in quota.parse(AGY, []):
        quota.note(team, "agy", None, x["window"], remaining=x["remaining"], models=x["models"], whole=True)
    assert pools.status(team)["pools"][0]["remaining"] == 1.0


# --- priority work ------------------------------------------------------------------------

def low(team, left=0.2, **extra):
    roster(team, {"preferred": {"models": ["astra*"], "reserve": 0.25}}, **extra)
    quota.note(team, "fleet", "astra-1", "day", remaining=left, resets_at=time.time() + 5000)


def model_for(team, agent, **trigger):
    r = Fleet({})
    r.turn_meta[agent] = {"trigger": trigger}
    return r.resolved_model(agent, "astra-1")[0]


def test_the_last_of_a_pool_is_for_priority_work(team):
    low(team)
    assert model_for(team, "coder", senders=["lead"]) == "neon-1"
    assert model_for(team, "coder", senders=["lead", "user"]) == "astra-1", "the operator's message"
    low(team, pool_priority={"agents": ["coder"]})
    assert model_for(team, "coder", senders=["lead"]) == "astra-1", "a named agent"
    low(team, left=0.5)
    assert model_for(team, "coder", senders=["lead"]) == "astra-1", "nothing is held back above the reserve"


def test_work_on_an_urgent_task_is_priority_named_or_owned(team):
    low(team)
    t = tasks.create(team, "fix it", "user", priority=1)
    slow = tasks.create(team, "tidy", "user", priority=3)
    tid = t["id"] if isinstance(t, dict) else t
    sid = slow["id"] if isinstance(slow, dict) else slow
    assert model_for(team, "coder", senders=["lead"], task_ids=[tid]) == "astra-1"
    assert model_for(team, "coder", senders=["lead"], task_ids=[sid]) == "neon-1"
    tasks.claim(team, tid, "coder")
    assert model_for(team, "coder", senders=["lead"]) == "astra-1"
    assert model_for(team, "lead", senders=["coder"]) == "neon-1"


def test_a_memory_turn_stays_where_its_conversation_is(team):
    low(team)
    assert Fleet({}).resolved_model("coder", "astra-1")[0] == "astra-1"


def test_the_reserve_is_spent_before_a_turn_is_lost(team):
    low(team, fallback_models=["neon-1"])
    quota.cool(team, "neon-1", 600)
    assert model_for(team, "coder", senders=["lead"]) == "astra-1"


def test_a_mixed_teams_turns_carry_what_makes_them_priority(team, monkeypatch):
    low(team)
    m = MixedRunner({"default": "evals_fleet:Fleet"})
    monkeypatch.setitem(sys.modules, "evals_fleet", sys.modules[__name__])
    m.turn_meta["coder"] = {"trigger": {"senders": ["user"]}}
    m.wake("coder", "go")
    assert m._sub("coder").log == [("coder", "astra-1")] and m.ran_on("coder") == "astra-1"


# --- the supervisor, and the record -----------------------------------------------------

def test_a_used_up_pool_moves_the_turn_and_does_not_stop_the_team(team):
    r = Fleet({}, full=("astra-1",), error="[error: usageLimitExceeded: x (insufficient_quota)]")
    load_transport("user").send("coder", "go")
    sup = Supervisor({"coder": "", "lead": ""}, r, quiet=True, require_review=False)
    try:
        sup.run_until_idle()
    finally:
        sup.close()
    assert r.log == [("coder", "astra-1"), ("coder", "neon-1")] and not (team / ".stop").exists()


def test_with_no_other_model_an_empty_account_still_stops_the_team(team):
    roster(team, fallback_models=[])
    r = Fleet({}, full=("astra-1",), error="[error: usageLimitExceeded: x (insufficient_quota)]")
    load_transport("user").send("coder", "go")
    sup = Supervisor({"coder": "", "lead": ""}, r, quiet=True, require_review=False)
    try:
        sup.run_until_idle()
    finally:
        sup.close()
    assert (team / ".stop").exists() and events(team)[-1] == "out", "and it is still on the record"


def test_a_team_with_no_pools_is_stopped_as_before(team):
    roster(team, {})
    r = Fleet({}, full=("astra-1",), error="[error: 429 too many requests (insufficient_quota)]")
    load_transport("user").send("coder", "go")
    sup = Supervisor({"coder": "", "lead": ""}, r, quiet=True, require_review=False)
    try:
        sup.run_until_idle()
    finally:
        sup.close()
    assert (team / ".stop").exists() and {m for _, m in r.log} == {"astra-1"}


def test_the_admin_page_reads_and_saves_them(team):
    from ateam.chat.server import App
    app = App(None, [team], "matt")
    name = next(iter(app.refresh()))
    app.pools(name, {"pools": {"p": {"models": ["neon*"]}}})
    st = app.admin(name)
    assert [p["name"] for p in st["pools"]["pools"]] == ["p"] and st["model_pools"] == {"p": {"models": ["neon*"]}}
    with pytest.raises(actions.OperatorError, match="list"):
        app.pools(name, {"fallback_models": "neon-1"})


def test_a_team_with_no_pools_is_not_asked_and_writes_nothing(team, monkeypatch):
    doc = roster(team)
    doc.pop("model_pools")
    (team / "roster.json").write_text(json.dumps(doc))
    monkeypatch.setattr(quota, "poll", lambda *a: pytest.fail("asked"))
    sup = Supervisor({"coder": "", "lead": ""}, Fleet({}), quiet=True, require_review=False)
    try:
        sup._watch_pools()
    finally:
        sup.close()
    assert not (team / pools.STATE).exists() and not (team / pools.LOG).exists()


def test_how_often_it_ran_out_and_what_was_left_over(team):
    day = 86400
    now = time.mktime((2026, 12, 20, 15, 0, 0, 0, 0, -1))
    rows = [("watching", 9, {}), ("out", 8, {}), ("back", 7.9, {}), ("out", 7.8, {}), ("back", 7.75, {}),
            ("reset", 5, {"unused": 0.4}), ("out", 3, {}), ("back", 2.9, {}), ("reset", 1, {"unused": 0.2})]
    for ev, ago, f in rows:
        pools._log(team, now - ago * day, "preferred", ev, **f)
    s = pools.status(team, now=now)["pools"][0]["stats"]
    assert (s["days"], s["days_out"], s["times_out"]) == (10, 2, 3)
    assert s["out_s"] == pytest.approx(0.25 * day, abs=5) and s["unused"] == 0.3 and s["resets"] == 2
    assert pools.status(team, days=4, now=now)["pools"][0]["stats"]["days_out"] == 1


def test_a_window_that_ends_with_quota_in_it_is_counted_once(team):
    now = time.time()
    quota.note(team, "fleet", "astra-1", "day", remaining=0.35, resets_at=now + 100)
    pools.tick(team, now)
    pools.tick(team, now + 101), pools.tick(team, now + 120)
    rows = [r for r in pools.history(team) if r["event"] == "reset"]
    assert [r["unused"] for r in rows] == [0.35]


def test_pools_are_set_from_the_app_and_what_it_does_not_show_is_kept(team):
    st = actions.set_pools(team, {"preferred": {"models": ["astra*", "nova*"], "reserve": 0.1, "out_patterns": ["dry"]}},
                           ["neon-1"], {"user": True, "tasks": ["P0"], "agents": ["lead"]})
    assert st["fallback_models"] == ["neon-1"] and st["priority"] == {"user": True, "tasks": ["P0"], "agents": ["lead"]}
    assert pools.of(pools.config(team), "nova-1") == ["preferred"]
    with pytest.raises(actions.OperatorError, match="nobody"):
        actions.set_pools(team, priority={"agents": ["nobody"]})
    actions.set_pools(team, {})
    doc = json.loads((team / "roster.json").read_text())
    assert "model_pools" not in doc and doc["fallback_models"] == ["neon-1"]


def test_the_models_no_pool_names_are_told(team, monkeypatch):
    monkeypatch.setattr(runner_lib, "list_models", lambda *a, **k: [{"id": "astra-3"}, {"id": "brand-new"}])
    st = pools.status(team)
    assert st["unpooled"] == ["brand-new"] and st["pools"][0]["offered"] == ["astra-3"]
    assert "offered but in no pool: brand-new" in pools.lines(st)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
