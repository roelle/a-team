"""A downstream team's requests of 2026-12-12, from a 16-agent team at 344 MB of
events: what a held call shows, a deep inbox, threads in the wrong place,
and distills that held the operator's mail.

1. How full an agent's context is was read off the last 256 KB of the event
   log, five minutes on that team; most agents had no turn in it, so
   rearm_tokens and compaction were never seen. It is kept per agent now.
2. A host's file tools passed "Path"; the trigger fell back to every string
   in the call, the file's contents included (44% false holds).
3. A bare trigger fanned out to 78 memories in one hold, each cut to a
   line, and norms were cut with them. Norms come whole now, and at most
   `max_memories` memories, the most exact first.
4. post_to_channel(*review*) matched every post that said "review" (43.5%
   were not reviews). A post is matched on where it went, its kind and
   whom it names.
5. 334 unread channel posts were read a few at a time until the context
   ran out, and the failed turn put them all back. check_inbox can
   summarize and mark them read; a failed turn no longer restores them.
6. A post replied under the operator's direct message; 25 replies copied it
   and showed loose in the channel. A thread must be a post in the channel.
   A task filed while answering a DM no longer links an older channel post.
7. Six distills ran back to back for 24 minutes while three of the
   operator's messages waited. One per pass now, and not before the
   operator's mail.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import channels, config, mcp_bus, mcp_memory, memory_log, triggers  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import Message  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["tpm", "coder", "qa"]


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "teams" / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [
        {"name": a, "role": "x"} for a in AGENTS]}))
    (td / "conversations.json").write_text(json.dumps({"coder": "conv-1"}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(td.parent))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    for var in ("ATEAM_WORKSPACE", "ATEAM_MEMORY_STORE", "ATEAM_MEMORY_CONFIG", "ATEAM_OBSERVER"):
        monkeypatch.delenv(var, raising=False)
    triggers.forget_cache()
    yield td
    triggers.forget_cache()


def save(team, name, body, trig, agent="coder"):
    out = mcp_memory.handlers(memory_log.open_store(team, agent), team)["save_memory"]({
        "name": name, "description": name, "content": body, "triggers": trig})
    triggers.forget_cache()
    return out


# --- 1. how full the context is ----------------------------------------------------------

def test_the_context_is_kept_per_agent_however_much_the_log_has_grown(team):
    from ateam.observer_file import FileObserver
    obs = FileObserver({"team_dir": str(team)})
    obs.record_turn("coder", "conv-1", 1.0, input_tokens=10, context_tokens=180_000)
    with (team / "events.jsonl").open("a") as f:           # 512 KB of other agents' calls
        line = json.dumps({"event": "tool_call", "agent": "qa", "tool": "x", "args": "y" * 400})
        for _ in range(512 * 1024 // len(line) + 1):
            f.write(line + "\n")
    assert triggers.context_tokens(team, "coder") == 180_000
    obs.record_turn("coder", "conv-1", 1.0, input_tokens=70_000)     # no context_tokens
    assert triggers.context_tokens(team, "coder") == 70_000


def test_a_team_recorded_before_still_reads_the_end_of_its_log(team):
    with (team / "events.jsonl").open("a") as f:
        f.write(json.dumps({"event": "turn", "agent": "coder", "context_tokens": 5}) + "\n")
    assert triggers.context_tokens(team, "coder") == 5


# --- 2. "Path" -------------------------------------------------------------------------

def test_a_path_argument_in_any_case_is_the_files_path():
    args = {"Path": "foo_test.py", "Content": "planned_matt_reply"}
    assert not triggers.matches("write_file(*planned_matt_reply*)", "write_file", args)
    assert triggers.matches("write_file(*_test.py)", "write_file", args)
    assert triggers.shape("write_file", args) == "write_file(*.py)"


# --- 3. what one hold shows -----------------------------------------------------------------

def test_a_hold_shows_norms_whole_and_the_five_most_exact_memories(team):
    rule = "## Pushing\n- Triggers: Bash(git push)\n\n" + ("Never push to main. " * 150)
    (team / "NORMS.md").write_text(rule)
    for i in range(30):
        save(team, f"bare-{i:02d}", f"bare note {i}", "Bash")
    save(team, "exact", "push with --force-with-lease", "Bash(git push)")
    save(team, "pattern", "check the remote first", "Bash(git *)")
    text = triggers.hold(team, "coder", "Bash", {"command": "git push origin main"})
    assert ("Never push to main. " * 150).strip() in text           # the norm, uncut
    assert text.count("## Your memory") == 5
    assert text.index("'exact'") < text.index("'pattern'") < text.index("'bare-")
    ev = [json.loads(l) for l in (team / "events.jsonl").read_text().splitlines()
          if '"triggered"' in l][-1]
    assert len(ev["shown"]) == 6 and len(ev["dropped"]) == 27      # 1 norm + 5; 27 logged


def test_the_record_ranks_memories_with_the_same_trigger(team):
    from ateam import trigger_learn
    for name in ("a", "b", "c"):
        save(team, name, f"note {name}", "Bash(make)")
    path = trigger_learn._path(team, "coder")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"scores": {
        "a\tBash(make)": {"memory": "a", "trigger": "Bash(make)", "written": True,
                          "helped": 0.0, "noise": 6.0},
        "c\tBash(make)": {"memory": "c", "trigger": "Bash(make)", "written": True,
                          "helped": 6.0, "noise": 0.0}}}))
    roster = json.loads((team / "roster.json").read_text())
    roster["memory_triggers"] = {"max_memories": 1}
    (team / "roster.json").write_text(json.dumps(roster))
    text = triggers.hold(team, "coder", "Bash", {"command": "make"})
    assert "'c'" in text and "'a'" not in text and "'b'" not in text


def test_a_held_calls_retry_goes_through_and_the_rest_wait_their_turn(team):
    """Downstream #35: with more matching memories than max_memories, the
    retry of a held call was held again with the next five, up to 15 times
    on one call."""
    for i in range(12):
        save(team, f"m{i:02d}", f"note {i}", "Bash(make*)")
    call = {"command": "make all"}
    assert triggers.hold(team, "coder", "Bash", call)
    assert triggers.hold(team, "coder", "Bash", call) == "", "the retry goes through"
    assert len(triggers.shown_memories(team, "coder")) == 5, "the dropped stay unseen"
    assert triggers.hold(team, "coder", "Bash", {"command": "make test"}), "the next call shows more"
    assert triggers.hold(team, "coder", "Bash", {"command": "make test"}) == ""
    assert triggers.hold(team, "coder", "Bash", call), "a retry goes through once, not forever"
    assert len(triggers.shown_memories(team, "coder")) == 12
    assert triggers.hold(team, "coder", "Bash", call) == ""
    assert triggers.hold(team, "coder", "Bash", call) == "", "nothing left to show"


def test_a_note_after_a_call_lets_no_later_call_through(team):
    save(team, "m", "note", "Bash(make*)")
    assert triggers.after(team, "coder", "Bash", {"command": "make"})
    save(team, "n", "another", "Bash(make*)")
    assert triggers.hold(team, "coder", "Bash", {"command": "make"})


def test_saving_one_more_bare_trigger_says_how_crowded_it_is(team):
    for i in range(5):
        save(team, f"m{i}", "x", "Bash")
    out = save(team, "m5", "x", "Bash")
    assert "6 of your memories come up on every Bash call" in out
    assert "come up on every" not in save(team, "exact", "x", "Bash(git push)")


# --- 4. post_to_channel ----------------------------------------------------------------------

def test_a_post_is_matched_on_its_kind_and_channel_not_its_prose():
    review = {"channel": "billing", "kind": "review", "content": "looks fine"}
    work = {"channel": "billing", "kind": "work", "content": "I will review this later"}
    assert triggers.matches("post_to_channel(kind=review)", "post_to_channel", review)
    assert not triggers.matches("post_to_channel(kind=review)", "post_to_channel", work)
    assert not triggers.matches("post_to_channel(*review*)", "post_to_channel", work)
    assert triggers.matches("post_to_channel(#billing)", "post_to_channel", work)
    named = {"channel": "ops", "content": "@roellem the run is done", "kind": "work"}
    assert triggers.matches("post_to_channel(*@roellem*)", "post_to_channel", named)
    in_code = {"channel": "ops", "content": "run `notify @roellem`", "kind": "work"}
    assert not triggers.matches("post_to_channel(*@roellem*)", "post_to_channel", in_code)


# --- 5. a deep inbox -------------------------------------------------------------------------------

def deep_inbox(team):
    channels.create(team, "billing", ["coder", "qa"])
    channels.create(team, "ops", ["coder", "qa"])
    qa = load_transport("qa")
    for i in range(300):
        channels.post(qa, team, "billing" if i % 3 else "ops", f"status {i}", kind="status"
                      if i % 2 else "work")
    channels.post(qa, team, "billing", "@coder can you look at the rounding?")
    load_transport("tpm").send("coder", "please take task 7")
    return load_transport("coder")


def test_a_summary_shows_what_is_for_you_and_counts_the_rest(team):
    coder = deep_inbox(team)
    out = mcp_bus._check_inbox(coder, {"summary": True})
    assert "please take task 7" in out and "can you look at the rounding" in out
    assert "status 1" not in out
    assert "#billing: 100 status, 100 work" in out and "#ops: 50 status, 50 work" in out
    assert len(coder.peek()) == 300                      # counted, not read


def test_channel_posts_are_marked_read_in_bulk_without_being_shown(team):
    coder = deep_inbox(team)
    out = mcp_bus._check_inbox(coder, {"ack_channel": "ops"})
    assert "marked 100 channel post(s)" in out and "status 0" not in out
    out = mcp_bus._check_inbox(coder, {"ack_channel": "*"})
    assert "marked 200 channel post(s)" in out
    left = coder.peek()
    assert sorted(m.content for m in left) == ["@coder can you look at the rounding?",
                                               "please take task 7"]


def test_ack_older_than_leaves_what_came_after(team):
    coder = load_transport("coder")
    channels.create(team, "ops", ["coder", "qa"])
    for ts, text in (("2026-12-10 09:00:00", "old"), ("2026-12-12 09:00:00", "new")):
        coder.requeue([Message(ts=ts, sender="qa", to="coder", content=text, kind="status",
                               channel="ops", quiet=True)])
    mcp_bus._check_inbox(coder, {"ack_older_than": "2026-12-11"})
    assert [m.content for m in coder.peek()] == ["new"]


def test_a_failed_turn_gives_back_the_direct_message_only(team):
    from ateam import receipts
    coder = deep_inbox(team)
    receipts.open_turn(team, "coder")                    # a supervised turn pulls its mail
    mcp_bus._check_inbox(coder)                          # reads as much as fits, then fails
    while coder.peek():
        mcp_bus._check_inbox(coder)
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        sup._restore_pulled_mail("coder", sup.transports["coder"], {"ts": "", "msgs": []})
    finally:
        sup.close()
    back = sorted(m.content for m in load_transport("coder").peek())
    assert back == ["@coder can you look at the rounding?", "please take task 7"]


# --- 6. threads ------------------------------------------------------------------------------------

def test_a_thread_is_a_post_in_the_same_channel(team):
    channels.create(team, "billing", ["coder", "qa"])
    channels.create(team, "ops", ["coder", "qa"])
    qa = load_transport("qa")
    root = channels.post(qa, team, "billing", "rounding plan")["id"]
    reply = channels.post(qa, team, "billing", "first reply", thread=root)["id"]
    assert channels.post(qa, team, "billing", "to a reply", thread=reply)["id"]   # legacy chains
    other = channels.post(qa, team, "ops", "elsewhere")["id"]
    load_transport("user").send("qa", "a direct message")
    dm = next(m.id for m in load_transport("qa").peek() if m.content == "a direct message")
    for bad, says in ((other, "is in #ops"), (dm, "is in a direct message"),
                      ("nope12345678", "no message has the id")):
        with pytest.raises(channels.ChannelError, match=says):
            channels.post(qa, team, "billing", "misplaced", thread=bad)


def test_a_task_made_answering_a_dm_is_not_linked_to_an_older_channel_post(team, monkeypatch):
    from ateam import mcp_tasks
    monkeypatch.setattr(mcp_tasks.heartbeat, "running", lambda td: {"pid": 1})
    channels.create(team, "billing", ["coder", "qa"])
    (team / "inflight.json").write_text(json.dumps({"coder": {"msgs": [
        {"id": "c1", "from": "qa", "channel": "billing"},
        {"id": "d1", "from": "user", "to": "coder"}]}}))
    chan, thread, origin = mcp_tasks._discussion(team, "coder", {})
    assert chan is None and thread is None and origin["id"] == "d1"
    (team / "inflight.json").write_text(json.dumps({"coder": {"msgs": [
        {"id": "d1", "from": "user", "to": "coder"},
        {"id": "c1", "from": "qa", "channel": "billing"}]}}))
    assert mcp_tasks._discussion(team, "coder", {})[:2] == ("billing", "c1")


# --- 7. distills between wakes -----------------------------------------------------------------------

class Remembering(ScriptedRunner):
    def __init__(self):
        super().__init__({})
        for a in AGENTS:
            self.remember_conversation(a, f"conv-{a}")


def test_one_agent_is_distilled_per_pass_and_never_before_the_operators_mail(team, monkeypatch):
    monkeypatch.setattr(config, "AUTO_CYCLE_MODE", "distill_only")
    sup = Supervisor(AGENTS, Remembering(), quiet=True)
    done = []
    sup.distill = lambda a: done.append(a) or (0, 0)
    try:
        for a in AGENTS:
            sup.observer.record_turn(a, f"conv-{a}", 1.0, context_tokens=500_000)
        sup.auto_cycle()
        assert done == ["tpm"]
        load_transport("user").send("qa", "where are we?")
        sup.auto_cycle()
        assert done == ["tpm"]                           # the operator's mail goes first
        sup.transports["qa"].acknowledge(sup.transports["qa"].fetch())
        sup.auto_cycle()
        sup.auto_cycle()
        sup.auto_cycle()
        assert done == ["tpm", "coder", "qa"]
    finally:
        sup.close()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
