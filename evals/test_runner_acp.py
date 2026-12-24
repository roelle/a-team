"""The ACP runner, against a scripted ACP agent (evals/fake_acp_agent.py).

Asked for: agents on any harness that speaks ACP, starting with OpenCode, so
a team can be collected from many agent platforms. These pin what the
runner owes the team on any of them: the session survives between turns,
the agent gets its brief and the team's MCP servers, its model is set, a
permission request is answered from the team's policy, and what it did is
on the record. A live OpenCode turn was run by hand (see the CHANGELOG).
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import config, pools, quota, runner as runner_lib  # noqa: E402
from ateam.runner_acp import AcpRunner, refusal_in, team_tool  # noqa: E402

FAKE = ROOT / "evals" / "fake_acp_agent.py"


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (tmp_path / "answers").mkdir()
    (td / "roster.json").write_text(json.dumps({
        "policy": {"refuse_paths": [str(tmp_path / "answers")]},
        "agents": [{"name": "coder", "role": "builds"}, {"name": "qa", "role": "reviews"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(tmp_path / "durable"))
    monkeypatch.setenv("FAKE_ACP_STATE", str(tmp_path / "fake.json"))
    monkeypatch.setenv("ATEAM_MODEL_CHECK", "0")
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.setattr(runner_lib, "RETRY_BASE_SECONDS", 0.0)
    return td


def runner(**config):
    return AcpRunner({"command": [sys.executable, str(FAKE)], **config})


def fake(team):
    return json.loads((team.parent / "fake.json").read_text())


def prompts(team):
    return ["".join(b["text"] for b in e["params"]["prompt"])
            for e in fake(team)["log"] if e["method"] == "session/prompt"]


def events(team, kind):
    return [json.loads(l) for l in (team / "events.jsonl").read_text().splitlines()
            if json.loads(l).get("event") == kind]


def test_the_session_survives_between_turns_and_the_brief_comes_once(team):
    r = runner()
    assert r.wake("coder", "first").endswith("first")
    assert r.conversation_id("coder") == "ses_1"
    r.wake("coder", "second")
    first, second = prompts(team)
    assert "coder" in first and first.endswith("first"), "a new session starts with the brief"
    assert second == "second", "a resumed one does not get it again"
    methods = [e["method"] for e in fake(team)["log"]]
    assert methods.count("session/new") == 1 and methods.count("session/resume") == 1
    assert fake(team)["sessions"]["ses_1"]["mcp"] == ["ateam_memory", "ateam_bus",
                                                      "ateam_tasks", "ateam_self"]


def test_a_session_the_harness_lost_is_started_again(team):
    r = runner()
    r.wake("coder", "first")
    st = fake(team)
    st["sessions"] = {}
    (team.parent / "fake.json").write_text(json.dumps(st))
    assert "heard" in r.wake("coder", "again")
    assert r.conversation_id("coder") == "ses_1" and len(fake(team)["sessions"]) == 1


def test_the_rosters_model_is_set_on_the_session(team):
    doc = json.loads((team / "roster.json").read_text())
    doc["agents"][0]["model"] = "small"
    (team / "roster.json").write_text(json.dumps(doc))
    assert runner().wake("coder", "go").startswith("[small]")
    doc["agents"][0]["model"] = "nonesuch"
    (team / "roster.json").write_text(json.dumps(doc))
    out = runner().wake("coder", "go")
    assert out.startswith("[error:") and "does not offer the model 'nonesuch'" in out


def test_a_permission_request_is_answered_from_the_teams_policy(team):
    r = runner()
    assert r.wake("coder", "run: ls -la") == "permission: once"
    answers = team.parent / "answers"
    assert r.wake("coder", f"run: cat {answers}/key.txt") == "permission: reject"
    calls = events(team, "tool_call")
    assert [c.get("error") is None for c in calls] == [True, False]


def test_what_the_agent_did_is_on_the_record(team):
    r = runner()
    r.wake("coder", "team-tool")
    call = events(team, "tool_call")[-1]
    assert call["tool"] == "send_to_teammate" and call["args"] == {"to": "qa", "content": "hi"}
    turns = events(team, "turn")
    assert turns[-1]["input_tokens"] == 100 and turns[-1]["context_tokens"] == 1000
    assert turns[-1]["cost_usd"] == 0.01
    r.wake("coder", "again")
    assert events(team, "turn")[-1]["cost_usd"] == 0.01, "the running total, as each turn's share"


def test_a_full_model_falls_back(team):
    doc = json.loads((team / "roster.json").read_text())
    doc["fallback_models"] = ["medium"]
    (team / "roster.json").write_text(json.dumps(doc))
    out = runner(model="big").wake("coder", "fail429")
    assert out.startswith("[medium]"), out
    assert quota.cooling(team, "big")


# --- agy ends a refused turn as if it had gone well, the refusal as its text ----------

OUT = "You have exhausted your quota on this model."


def put(team, **keys):
    doc = json.loads((team / "roster.json").read_text())
    (team / "roster.json").write_text(json.dumps({**doc, **keys}))


def test_a_quota_refusal_worded_as_a_reply_moves_the_turn_and_marks_the_pool(team):
    put(team, fallback_models=["medium"], model_pools={"best": {"models": ["big"], "window": "20h"}})
    r = runner(model="big")
    assert r.wake("coder", f"refused: {OUT}").startswith("[medium]")
    assert json.loads((team / "pools.json").read_text())["best"]["out"]
    assert r.conversation_id("coder") == "ses_1", "in the conversation it was in"


def test_without_a_fallback_it_is_a_failure_that_costs_no_conversation(team):
    out = runner(model="big").wake("coder", f"refused: {OUT}")
    assert out.startswith("[error:") and OUT in out
    assert runner_lib.is_retryable(out), "two failures with no passing cause retire a conversation"
    assert not any(p in out.lower() for p in config.BUDGET_HALT_PATTERNS), "one model is not the account"


def test_a_busy_server_is_not_an_empty_pool(team):
    put(team, fallback_models=["medium"], model_pools={"best": {"models": ["big"]}})
    out = runner(model="big").wake(
        "coder", "refused: Our servers are experiencing high traffic right now, please try again in a minute.")
    assert out.startswith("[medium]") and not (team / "pools.json").exists()


@pytest.mark.parametrize("said", [
    "Your AI credits balance is too low to continue.",
    "Your organization is out of prepaid AI credits. Contact your administrator to add more credits.",
    "Your organization's prepaid balance is insufficient. Contact your administrator to add funds."])
def test_an_account_with_no_credit_is_the_accounts_failure(team, said):
    out = runner(model="big").wake("coder", f"refused: {said}")
    assert out.startswith("[error:") and any(p in out.lower() for p in config.BUDGET_HALT_PATTERNS)
    assert not runner_lib.is_retryable(out) and not pools.says_out(out)


@pytest.mark.parametrize("text,idle,refused", [
    (f"Done.\n\u26a0 {OUT}\n", False, True), (f"\n\u26a0\ufe0f {OUT} It resets in 3h.\n", False, True),
    (f"\n\u26a0 {OUT}\nCarrying on: done.", False, False), (f'It says "{OUT}"', False, False),
    (f"> \u26a0 {OUT}", False, False), ("\u26a0 Blocked on Matt: which quota?", True, False),
    ("Tests pass.\n\u26a0 The build quota is exhausted.\n", False, False),
    ("\n\u26a0 Something new went wrong.\n", True, True), ("\n\u26a0 Something new went wrong.\n", False, False)])
def test_only_what_the_harness_ended_on_is_a_refusal(text, idle, refused):
    assert bool(refusal_in(text, idle=idle)) == refused


def test_a_pools_own_words_are_looked_for_there_too(team):
    put(team, fallback_models=["medium"],
        model_pools={"best": {"models": ["big"], "out_patterns": ["come back tomorrow"]}})
    from ateam.supervisor import Supervisor
    from ateam.transport import load as load_transport
    load_transport("user").send("coder", "refused: That is all, come back tomorrow.")
    sup = Supervisor({"coder": ""}, runner(model="big"), quiet=True, require_review=False)
    try:
        sup.run_until_idle()
    finally:
        sup.close()
    models = [e["params"]["value"] for e in fake(team)["log"] if e["method"] == "session/set_config_option"]
    assert len(prompts(team)) == 2 and models == ["medium"], "the same mail, on the next model"


def test_a_refusal_is_not_kept_as_a_handover(team):
    r = runner(model="big", handover={"at": 5000})
    out = r.wake("coder", f"context:9000 refused: {OUT}")
    assert OUT in out and r.conversation_id("coder") == "ses_1"
    assert not (team / "handovers").exists()


def test_the_models_are_the_harnesss_own(team):
    got = AcpRunner.list_models({"command": [sys.executable, str(FAKE)]})
    assert [m["id"] for m in got] == ["big", "small", "medium"]


def test_the_check_a_plugin_runs(team):
    answers = team.parent / "answers"
    run = lambda doc: subprocess.run(  # noqa: E731
        [sys.executable, "-m", "ateam.runner_acp", "check"], input=json.dumps(doc),
        capture_output=True, text=True, cwd=ROOT)
    no = run({"agent": "coder", "tool": "read", "args": {"filePath": f"{answers}/key.txt"}})
    assert no.returncode == 2 and "refuse_paths" in no.stdout
    yes = run({"agent": "coder", "tool": "read", "args": {"filePath": str(ROOT / "README.md")}})
    assert yes.returncode == 0


def test_team_tools_are_named_as_the_policy_knows_them():
    assert team_tool("ateam_bus_send_to_teammate") == "send_to_teammate"
    assert team_tool("ateam_tasks_create_task") == "create_task"
    assert team_tool("bash") == "bash"


def test_a_harness_that_is_not_installed_says_so(team):
    out = AcpRunner({"command": ["no-such-harness-here", "acp"]}).wake("coder", "go")
    assert out.startswith("[error:") and "not installed" in out


# --- a session that lost the team's tools ------------------------------------------------------
# Seen live: the roster's first workspace changed, OpenCode resumed the
# manager's session in the new directory without its team servers, and the
# manager went deaf -- every reply stayed in its own transcript.

def methods(team):
    return [e["method"] for e in fake(team)["log"]]


def test_a_session_resumes_while_its_workspace_and_servers_are_unchanged(team):
    r = runner()
    r.wake("coder", "first")
    assert "heard" in r.wake("coder", "second")
    assert methods(team).count("session/new") == 1 and methods(team).count("session/resume") == 1


def test_a_changed_workspace_starts_a_new_conversation_and_says_why(team):
    r = runner()
    r.wake("coder", "first")
    (team.parent / "workspace2").mkdir()
    doc = json.loads((team / "roster.json").read_text())
    doc["workspaces"] = [str(team.parent / "workspace2")]
    (team / "roster.json").write_text(json.dumps(doc))
    assert "heard" in r.wake("coder", "again")
    assert methods(team).count("session/new") == 2 and "session/resume" not in methods(team)
    assert "this is a new conversation" in prompts(team)[-1]
    assert [e["conversation"] for e in events(team, "session_retired")] == ["ses_1"]
    convs = json.loads((team / "conversations.json").read_text())
    assert convs["coder"] == "ses_2"                  # the file's shape is unchanged


def test_a_session_from_before_signatures_is_resumed_not_retired(team):
    r = runner()
    r.wake("coder", "first")
    (team / "acp_mounts.json").unlink()
    assert "heard" in r.wake("coder", "again")
    assert methods(team).count("session/new") == 1


def test_a_turn_whose_team_tools_were_missing_fails_and_the_next_starts_fresh(team):
    r = runner()
    out = r.wake("coder", "unavailable")
    assert out.startswith("[error:") and "lost the team's tools" in out
    assert not runner_lib.is_retryable(out) and not runner_lib.is_capacity(out)   # requeued
    assert r.conversation_id("coder") is None
    assert "heard" in r.wake("coder", "again")
    assert methods(team).count("session/new") == 2


# --- a handover when the conversation grows long ---------------------------------------------
# Every step re-reads the whole conversation: a coder's ran from 24k to 225k
# tokens over 401 calls and cost $12, 95% of it re-reading.

def test_past_the_limit_the_agent_hands_over_and_carries_on_fresh(team):
    r = runner(handover={"at": 50_000})
    assert "heard" in r.wake("coder", "first context:20000")
    assert not (team / "handovers").exists()
    out = r.wake("coder", "second context:60000")
    assert "heard" in out                                   # the turn's own reply
    assert prompts(team)[-1].startswith("Your conversation has grown long")
    assert r.conversation_id("coder") is None               # retired
    ho = json.loads((team / "handovers" / "coder.json").read_text())
    assert ho["used"] == 60000 and ho["text"].startswith("HANDOVER: on branch feat-1")
    r.wake("coder", "third")
    first = prompts(team)[-1]
    assert "Handover from your previous conversation, which reached 60,000 tokens" in first
    assert "HANDOVER: on branch feat-1" in first and first.rstrip().endswith("third")
    assert not (team / "handovers" / "coder.json").exists()   # given once
    assert methods(team).count("session/new") == 2
    assert [e["used"] for e in events(team, "handover")] == [60000]


def test_past_the_hard_limit_the_turn_is_cut_handed_over_and_its_mail_goes_back(team):
    r = runner(handover={"at": 50_000, "hard": 80_000}, timeout=5)
    out = r.wake("coder", "big job context:90000 wait-for-cancel")
    assert out.startswith("[error:") and "cut and handed over" in out
    assert not runner_lib.is_retryable(out) and not runner_lib.is_capacity(out)
    assert "session/cancel" in methods(team)
    assert r.conversation_id("coder") is None
    assert (team / "handovers" / "coder.json").exists()
    assert events(team, "handover")[-1]["cut"] is True


def test_a_conversation_started_from_a_handover_does_not_hand_over_at_once(team):
    r = runner(handover={"at": 50_000})
    (team / "handovers").mkdir()
    (team / "handovers" / "coder.json").write_text(json.dumps({"used": 120000, "text": "HANDOVER: x"}))
    r.wake("coder", "carry on context:60000")
    assert not (team / "handovers" / "coder.json").exists() and r.conversation_id("coder") == "ses_1"


def test_a_new_conversation_that_grows_past_the_limit_in_its_first_turn_hands_over(team):
    """OpenCode may report the context only late in a turn (seen live: once,
    at 60,893): the first reading is no baseline."""
    r = runner(handover={"at": 50_000})
    r.wake("coder", "a long first turn context:60000")
    assert (team / "handovers" / "coder.json").exists() and r.conversation_id("coder") is None


def test_the_plugins_step_by_step_context_cuts_a_long_turn_where_it_stands(team):
    """ACP reports the context only when a turn ends: a turn that ran 30
    minutes to 102k tokens was never told. The plugin's per-step figure is."""
    r = runner(handover={"at": 50_000, "hard": 120_000}, timeout=5)
    out = r.wake("coder", "keep going plugin-tokens:130000 wait-for-cancel")
    assert "cut and handed over" in out
    assert events(team, "handover")[-1]["used"] == 130000


def test_the_plugins_figure_brings_the_note_in_the_turn(team):
    (team / "inflight.json").write_text(json.dumps({"coder": {"ts": "T1", "msgs": []}}))
    r = runner(handover={"at": 50_000})
    r.wake("coder", "first")
    r.wake("coder", "work plugin-tokens:70000")
    notes = json.loads((team / "steer" / "coder.json").read_text()).get("notes") or []
    assert any("holds 70,000 tokens" in n for n in notes)


def test_a_figure_from_another_session_or_an_earlier_turn_is_ignored(team):
    (team / "acp_context").mkdir()
    (team / "acp_context" / "coder.json").write_text(json.dumps(
        {"session": "ses_1", "used": 900000, "ts": 1.0}))             # long ago
    r = runner(handover={"at": 50_000, "hard": 120_000})
    assert "heard" in r.wake("coder", "small")
    assert not (team / "handovers").exists()


def test_without_handover_configured_a_long_conversation_carries_on(team):
    r = runner()
    r.wake("coder", "first context:500000")
    r.wake("coder", "second")
    assert methods(team).count("session/new") == 1
    assert not any(p.startswith("Your conversation has grown long") for p in prompts(team))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
