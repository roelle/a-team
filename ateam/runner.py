"""Pluggable agent runner — *how* an agent is woken to do work.

Third seam, same pattern as ateam/transport.py (how messages move) and
ateam/memory.py (where knowledge lives). These are orthogonal: you can run
agents through the agy CLI while messages travel over a custom bus and memory
lives in a shared database, changing any one without touching the others.

    ATEAM_RUNNER=ateam.runner_agy:AgyRunner        # default
    ATEAM_RUNNER=ateam.runner_sdk:SdkRunner        # where the SDK is installed
    ATEAM_RUNNER=ateam.runner_claude:ClaudeRunner  # on Claude, with an API key
    ATEAM_RUNNER=ateam.runner_codex:CodexRunner    # on OpenAI, through Codex
    ATEAM_RUNNER_CONFIG='{"binary": "agy"}'          # optional, JSON

Why this exists: without it, delivery is passive — mail sits in an inbox until
somebody thinks to check. A runner lets the supervisor *wake* an agent when work
arrives, so a message from a teammate causes work the same way a message from
the user does. That is the difference between a team and a shared mailbox.

Implement `wake`. See runner_template docs in the class below.
"""
import importlib
import json
import os
import random
import re
import sys
import threading
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

from . import origin
from .names import current_spec

# The default must be the runner that works everywhere. runner_sdk needs
# google-antigravity, which the plugin deliberately excludes to stay
# standard-library-only, so defaulting to it leaves a fresh install unable to
# load any runner at all. SdkRunner is better where its dependency exists —
# opt in with ATEAM_RUNNER, or per agent via runner_mixed.
# Transient provider failures, by the text they arrive as. A capacity spike on
# the model provider killed two unattended runs in ten minutes: the SDK retried
# twice, gave up, and the supervisor logged it and moved on -- losing a run with
# real state in it. Retrying here costs a sleep; not retrying costs the episode.
RETRYABLE = ("503", "529", "unavailable", "overloaded", "high demand", "high traffic", "429",
             "resource_exhausted", "exhausted your quota", "rate limit", "timeout", "temporarily")
RETRY_ATTEMPTS = int(os.environ.get("ATEAM_RETRY_ATTEMPTS", 4))
RETRY_BASE_SECONDS = float(os.environ.get("ATEAM_RETRY_BASE", 5))


#: Of those, the ones that say this model has no room just now -- out of
#: quota, or out of capacity -- rather than that the call went wrong. Another
#: model may well have room.
CAPACITY = ("429", "503", "529", "overloaded", "unavailable", "high demand", "high traffic",
            "resource_exhausted", "exhausted your quota", "rate limit", "rate_limit", "too many requests")
#: How long a model that refused for capacity is passed over, when the
#: roster names models to fall back to and no `fallback_cooldown` is set.
COOLDOWN_S = 600


def is_capacity(text: str) -> bool:
    """True if this failure says the model is out of room for now."""
    low = (text or "").lower()
    return is_retryable(text) and any(k in low for k in CAPACITY)


#: A turn that ran out its time after at least this many refusals for
#: capacity inside it is a capacity failure, not a slow turn.
CAPACITY_TIMEOUT_REFUSALS = 2


def capacity_note(seen) -> str:
    """For the error of a turn that ran past its time: what it was refused.

    A host that retries a 503 inside the turn can spend the turn's whole
    clock being refused. That turn ended as "ran past 600s", which reads as
    a slow agent: not a capacity failure, so it never fell back to another
    model, and the next turn went to the same one. `seen` is what the turn
    reported along the way (retry notices, stderr lines); with
    CAPACITY_TIMEOUT_REFUSALS or more refusals for capacity among them, this
    says so in the words is_capacity reads. Otherwise "".
    """
    refusals = [str(x) for x in seen or () if x and is_capacity(str(x))]
    if len(refusals) < CAPACITY_TIMEOUT_REFUSALS:
        return ""
    return (f" after the provider refused it {len(refusals)} times for capacity "
            f"(last: {' '.join(refusals[-1].split())[:200]})")


def is_capacity_timeout(text: str) -> bool:
    """A turn that ran out its time being refused for capacity: see capacity_note."""
    low = (text or "").lower()
    return ("ran past" in low or "timed out" in low) and "refused it" in low and is_capacity(text)


def is_retryable(text: str) -> bool:
    """True if this failure is worth waiting out rather than reporting."""
    low = (text or "").lower()
    # A model that does not exist is not a capacity problem, and retrying it
    # four times just spends four times as long being wrong.
    if "not found" in low or "not supported" in low or "api key" in low:
        return False
    return any(k in low for k in RETRYABLE)


def with_retry(fn, *, attempts: int | None = None, on_wait=None, on_capacity=None):
    """Run fn(), retrying transient provider failures with backoff.

    fn returns a result; a result that is a string starting with "[error:" is
    treated as a failure, since that is how runners report rather than raise.

    `on_capacity(error)`, on a failure that says the model is out of room:
    True if the next attempt will run on another model, which is then tried
    at once -- waiting out one model's limit is pointless when the next
    attempt is not on it.
    """
    attempts = attempts or RETRY_ATTEMPTS
    last = None
    for i in range(attempts):
        try:
            out = fn()
            if not (isinstance(out, str) and out.startswith("[error:")
                    and is_retryable(out)):
                return out
            last = out
        except Exception as e:              # noqa: BLE001 - runners must not raise
            if not is_retryable(str(e)):
                raise
            last = f"[error: {type(e).__name__}: {e}]"
        if i < attempts - 1 and on_capacity and is_capacity(last) and on_capacity(last):
            continue
        if is_capacity_timeout(last):
            # It had its time. Another model gets another go, above; the
            # same one, waited for again, is the timeout over again.
            return last
        if i < attempts - 1:
            # Jittered exponential backoff: a capacity spike hits every agent at
            # once, and synchronised retries reproduce the spike.
            delay = RETRY_BASE_SECONDS * (2 ** i) * (0.5 + random.random())
            if on_wait:
                on_wait(i + 1, delay, last)
            time.sleep(delay)
    return last


DEFAULT_RUNNER = "ateam.runner_agy:AgyRunner"


class Runner(ABC):
    """Starts or resumes one agent turn with a message it must act on.

    ## The completion contract

    A runner must be able to detect that a turn **ended**. It need not be able
    to read what the agent said. That is a far weaker requirement than it
    looks, and stating it is deliberate: a host that exposes only
    fire-and-forget verbs and returns no transcript can still satisfy it with
    a lifecycle hook, a status file, a queue message, or a line appended to a
    log. Agents publish to teammates and to the user over the bus, not through
    this return value, so a runner that can only report "done" loses nothing
    the rest of the system depends on. See `wake` for what to return when no
    reply text exists.

    That last sentence was false for one caller for some time, and the cost of
    a contract nobody enforces is worth stating once: `retro()` parsed this
    return value for its three sections, so on a runner honouring the contract
    exactly, a full retrospective produced a report reading "(missing or
    invalid)" and never wrote NORMS.md -- team-level learning silently did not
    happen, while agent-level learning worked because distillation measures
    files on disk. Retro answers now go to disk too (`ateam/retro_store.py`,
    the `record_retro` tool). Anything else that grows a dependency on reply
    text is a bug in that caller, not a requirement on your runner.

    ## Capability flags

    Three properties this project documents as invariants are provided by the
    *runner*, not by the core. A runner that cannot provide one must say so
    rather than let an operator assume otherwise. All default to False,
    because the honest default for "can you do this?" is no.

    The point is not to rank runners. It is that a check which could not run
    must never be reported as a check that found nothing -- the same rule this
    project already applies to test files that collect no tests and to a bench
    that cannot be verified. A silent zero and a real zero must not look alike.
    """

    #: shown in supervisor output so you can tell which runner is live
    label = "runner"

    #: True if this runner records every tool call to ATEAM_AUDIT_LOG, in a
    #: location agents cannot reach. Grading, succession scoring and every
    #: "did they actually check?" question read that log against the bus.
    #: When False, those tools must report that evidence was not OBSERVABLE --
    #: never that the team produced none.
    supports_audit = False

    #: True if this runner puts each tool call on the record itself
    #: (observer.record_tool_call). Where it does not, the host's post-tool
    #: hook does (ateam.hook_step), and the hook must not where the runner
    #: already has: the supervisor writes this into the turn's ledger entry.
    records_calls = False

    #: True if this runner confines agents to granted workspace directories.
    #: When False, containment is whatever the underlying host enforces, which
    #: ateam neither sets nor can observe: roster `workspaces` and
    #: ATEAM_EXTRA_WORKSPACES have no effect. Anything that depends on an
    #: agent being UNABLE to read a path -- answer keys, another team's
    #: memories -- needs a different mechanism on such a runner. Containment
    #: belongs to whoever owns the process; ateam should say so plainly
    #: rather than imply a guarantee it is not making.
    supports_containment = False

    #: True if this runner takes the model per turn and keeps a conversation
    #: across a model change, so a switch needs no cycle. False (the
    #: default) means the model is bound when a conversation starts, and the
    #: supervisor distills and starts a fresh conversation to switch.
    switches_model_in_conversation = False

    #: True if this runner enforces roster capability scoping -- `tools_off`
    #: and `workers` -- by withholding the tool schema from the model. This is
    #: the load-bearing half of "roles are enforced by capability, not
    #: instruction", and it was undeclared while the introspection server told
    #: every agent its `tools_off` list as settled fact. Measured: a manager
    #: whose roster entry read tools_off: [create_file, edit_file] and "Does
    #: not write the work" ran `sed -i` on the fixture it was auditing. Prose
    #: that says "please don't" decays under deadline pressure; a schema the
    #: model never sees cannot be reached for. On a runner where nothing
    #: withholds it, the roster entry is a statement of intent, and anything
    #: reporting it must say which of the two it is.
    supports_capability_scoping = False

    #: True if begin() returns a handle that can be polled by a *different*
    #: process -- one that identifies the turn on the host, not a thread in
    #: this one. The supervisor keeps such handles across its own restarts;
    #: a non-resumable turn dies with the process and its mail is redelivered.
    resumable = False

    #: True if this runner delivers mail as a one-line summary and lets the
    #: agent read it with check_inbox, instead of pasting every body into the
    #: wake prompt. See Supervisor.wake_prompt.
    inbox_pull = False

    def __init__(self, config: dict | None = None, observer=None):
        self.config = config or {}
        self._observer = observer
        # Per-agent context the supervisor sets before a turn and a runner
        # folds into the turn event it records: what woke the agent, which
        # hop it is. Pop it in record_turn's kwargs; see turn_meta().
        self.turn_meta: dict[str, dict] = {}
        self._turns: dict[str, dict] = {}
        self._turns_lock = threading.Lock()
        self._turn_done = threading.Condition(self._turns_lock)

    # --- non-blocking turns ----------------------------------------------------
    #
    # The supervisor dispatches with begin()/poll(), so several agents can
    # take turns at once and a twelve-minute turn holds nobody else up.
    # A runner that only knows how to wake() gets these for free: begin()
    # runs wake() on a thread and poll() reports when it returned. A runner
    # on a host that runs turns out of process overrides them with handles
    # that mean something to the host -- see runner_host.py -- and sets
    # `resumable` so the supervisor can pick the turn back up after a restart.

    def begin(self, agent: str, message: str) -> dict:
        """Start a turn and return a JSON-serialisable handle for poll().

        Returns once the turn has actually started, so the order in which the
        supervisor begins turns is the order in which agents are woken.
        """
        self._turn_state()
        tid = uuid.uuid4().hex[:12]
        started = threading.Event()
        rec = {"agent": agent, "reply": None, "raised": None, "cancelled": False}
        with self._turns_lock:
            self._turns[tid] = rec

        def run():
            started.set()
            try:
                reply = self.wake(agent, message)
            except BaseException as e:          # noqa: BLE001 - the turn must report
                reply, raised = f"[error: {type(e).__name__}: {e}]", e
            else:
                raised = None
            with self._turn_done:
                rec["reply"], rec["raised"] = reply, raised
                self._turn_done.notify_all()

        threading.Thread(target=run, name=f"turn-{agent}-{tid}", daemon=True).start()
        started.wait(timeout=5)
        return {"id": tid, "agent": agent, "thread": True}

    def _turn_state(self) -> None:
        # Subclasses that skip super().__init__() still get working turns.
        if not hasattr(self, "_turns_lock"):
            self.turn_meta = getattr(self, "turn_meta", {})
            self._turns = {}
            self._turns_lock = threading.Lock()
            self._turn_done = threading.Condition(self._turns_lock)

    def poll(self, handle: dict) -> str | None:
        """The reply once the turn has ended, else None.

        An exception the turn raised is returned as "[error: ...]" and left on
        the handle under "raised", so the caller can tell a runner that
        reported a failure from one that crashed.
        """
        self._turn_state()
        with self._turns_lock:
            rec = self._turns.get(handle.get("id", ""))
            if rec is None:
                # Not ours: a handle from before this process started. A
                # thread cannot be resumed, so the turn is over as far as we
                # can tell, and the mail it carried is still in the inbox.
                return "[error: turn was started by a previous process and cannot be resumed]"
            if rec["reply"] is None:
                return None
            handle["raised"] = repr(rec["raised"]) if rec["raised"] else None
            del self._turns[handle["id"]]
            return rec["reply"]

    def cancel(self, handle: dict) -> None:
        """Best effort. A thread cannot be killed; its result is discarded."""
        self._turn_state()
        with self._turns_lock:
            rec = self._turns.get(handle.get("id", ""))
            if rec is not None:
                rec["cancelled"] = True

    def wait_turn(self, timeout: float) -> None:
        """Block until some turn ends or `timeout` passes.

        The supervisor calls this instead of sleeping while turns are in
        flight. Host runners whose turns end out of process override it with
        a short sleep.
        """
        self._turn_state()
        with self._turn_done:
            # wait_for, not wait: a turn that ended between the caller's last
            # poll and this call would otherwise be waited on for the full
            # timeout, and nothing in the turn's thread can know to wake us.
            self._turn_done.wait_for(
                lambda: any(r["reply"] is not None for r in self._turns.values()),
                timeout=timeout)

    def meta_for(self, agent: str) -> dict:
        """What the supervisor recorded about this turn, for record_turn."""
        return getattr(self, "turn_meta", {}).pop(agent, {})

    @property
    def observer(self):
        if self._observer is None:
            from . import observer as observer_lib
            self._observer = observer_lib.load()
        return self._observer

    @observer.setter
    def observer(self, value):
        self._observer = value

    # --- conversation continuity, shared by every runner -------------------
    #
    # An agent keeps one conversation, and which one is recorded in
    # <team_dir>/conversations.json so a human can walk into it
    # (`python -m ateam.session <agent>`). This lives on the base class
    # because both runners need it and two copies would drift: the SDK runner
    # once wrote its sessions into the CLI's conversation store without
    # recording their ids, so they existed but nobody could find them.

    @property
    def team_dir(self):
        from pathlib import Path
        env = os.environ.get("ATEAM_TEAM_DIR")
        if env:
            return Path(env)
        from . import scope
        return scope.load().team_dir()

    @property
    def conversations_path(self):
        return self.team_dir / "conversations.json"

    def conversations(self) -> dict:
        try:
            return json.loads(self.conversations_path.read_text())
        except (OSError, ValueError):
            return {}

    def conversation_id(self, agent: str) -> str | None:
        return self.conversations().get(agent)

    def launch(self, agent: str) -> dict | None:
        """What this runner would start for `agent`: {"command", "env"}, or
        None if it cannot say.

        `python -m ateam.runner render` and `... env` print this so an
        operator can see, before a turn, exactly what the host would be
        handed -- the argv (placeholders filled) and the environment. The
        base runner drives its model in-process and has no command line to
        show, so it returns None; a host runner that shells out overrides
        this. It must not start anything: it is a description.
        """
        return None

    def remember_conversation(self, agent: str, conv_id: str) -> None:
        if not conv_id:
            return
        convs = self.conversations()
        if convs.get(agent) == conv_id:
            return
        convs[agent] = conv_id
        self.conversations_path.parent.mkdir(parents=True, exist_ok=True)
        self.conversations_path.write_text(
            json.dumps(convs, indent=2, sort_keys=True))

    @property
    def retired_path(self):
        return self.team_dir / "conversations_retired.jsonl"

    @classmethod
    def list_models(cls, config: dict | None = None) -> list[dict] | None:
        """The models this runtime can run, as [{"id", "label"}], or None if
        it cannot say. `id` is exactly what model_id() produces for a choice,
        so a roster or override can be checked against it before a turn
        fails on it. Classmethod: answering must not need a session.

        An entry may also carry "remaining", "resets_at" and "cost" (see
        ateam.quota); list_models() below adds what turns have shown."""
        return None

    def note_quota(self, model: str | None, window: str, **seen) -> None:
        """Report a limit seen during a turn: how much is left ("remaining",
        0-1), when it resets ("resets_at"), and the rest of quota.note's
        fields. The app and the model listing show it; for a host adapter,
        this is how its runtime's quota reaches them."""
        from . import quota
        try:
            quota.note(self.team_dir, self.label, model, window, **seen)
        except Exception as e:      # never the reason a turn fails
            print(f"    quota not recorded: {type(e).__name__}: {e}", flush=True)

    def read_quota(self):
        """Ask the runtime how much quota is left: what it prints, for
        quota.parse, or None if it cannot be asked. No model call."""
        return None

    def ran_on(self, agent: str) -> str | None:
        """The model `agent`'s last turn was sent to."""
        return getattr(self, "_ran_on", {}).get(agent)

    @classmethod
    def model_id(cls, model: str | None, effort: str | None = None) -> str | None:
        """The identifier this runtime is given for (model, effort)."""
        return model

    def resolved_model(self, agent: str, model: str | None,
                       effort: str | None = None) -> tuple[str | None, str | None]:
        """The model (and effort) `agent` should run on: an operator override
        from ateam.models if one is in force, else what was passed in --
        the roster's choice. Every runner asks this, so an override means the
        same thing on all of them."""
        turn = getattr(self, "_turn_models", {}).get(agent)
        if turn:
            return turn
        from . import models
        try:
            m, e, _ = models.resolve(self.team_dir, agent, model, effort)
        except Exception:
            m, e = model, effort
        m = self._past_cooldowns(agent, m)
        if not hasattr(self, "_ran_on"):
            self._ran_on = {}
        self._ran_on[agent] = m
        return m, e

    # --- falling back when a model has no room ----------------------------
    #
    # A 429 or a 503 says this model has no room for now, not that the call
    # was wrong; retrying the same model waits out a limit that another model
    # does not have. With "fallback_models" in the roster -- top level, or
    # an agent's own entry, which wins -- such a failure cools the model down
    # for "fallback_cooldown" seconds (COOLDOWN_S unless set), team-wide,
    # and every agent on it runs on the first of its fallbacks that is not
    # cooling and that this runner offers, until it is over. With none named,
    # nothing changes: the same model, retried with backoff. A refusal that
    # says when the limit resets is believed over the fixed time; one that
    # empties a pool of models passes over the whole pool (ateam.pools).

    def _roster_setting(self, agent: str, key: str):
        from . import roster as roster_lib
        try:
            doc = roster_lib.load(Path(self.team_dir) / "roster.json")
        except Exception:
            return None
        entry = next((a for a in doc.get("agents", []) if a.get("name") == agent), {})
        return entry[key] if key in entry else doc.get(key)

    def fallback_models(self, agent: str) -> list[str]:
        """The models `agent` may move to when its own has no room, in order."""
        v = self._roster_setting(agent, "fallback_models") if self.team_dir else None
        return [str(m) for m in (v if isinstance(v, list) else [v] if v else []) if m]

    def _past_cooldowns(self, agent: str, model: str | None) -> str | None:
        """`model`, unless it is cooling or the runner no longer lists it:
        then the first of the agent's fallbacks that is neither."""
        if not model or not self.team_dir:
            return model
        from . import pools, quota
        first = not pools.config(self.team_dir) or pools.is_priority(
            self.team_dir, agent, (getattr(self, "turn_meta", {}).get(agent) or {}).get("trigger"))

        def free(m: str, priority: bool = True) -> bool:
            return (not quota.cooling(self.team_dir, m)
                    and not pools.blocked(self.team_dir, m, priority)
                    and model_available(m, team_dir=self.team_dir) is not False)
        if free(model, first):
            return model
        others = [m for m in self.fallback_models(agent) if m != model]
        for alt in others:
            if free(alt, first):
                return alt
        # Nowhere else to go: a pool's reserve is better used than a turn lost.
        return next((m for m in [model, *others] if not first and free(m)), model)

    def cool_down(self, agent: str, error: str) -> bool:
        """`agent`'s turn was refused for capacity: cool the model it ran on,
        if it has somewhere to fall back to. True if its next attempt runs on
        another model."""
        ran = getattr(self, "_ran_on", {}).get(agent)
        if not ran or not self.team_dir:
            return False
        from . import pools, quota
        # Its pool is marked out whether or not there is a fallback: how often
        # it runs out is on the record either way.
        out_until = pools.refused(self.team_dir, ran, error)
        if not self.fallback_models(agent) or not (out_until or is_capacity(error)):
            return False
        if out_until:
            secs = out_until - time.time()
        else:
            secs = self._roster_setting(agent, "fallback_cooldown")
            secs = secs if isinstance(secs, (int, float)) and not isinstance(secs, bool) else COOLDOWN_S
            resets = pools.reset_in(error)
            quota.cool(self.team_dir, ran, resets - time.time() if resets else secs, error)
            secs = resets - time.time() if resets else secs
        nxt = self._past_cooldowns(agent, ran)
        if nxt == ran:
            return False
        print(f"    {agent}: {ran} has no room ({error[:120]}); running on {nxt} "
              f"for the next {secs / 60:g} min", flush=True)
        try:
            self.observer.record_event("model_fallback", agent=agent, model=ran,
                                       to=nxt, seconds=round(secs, 1), error=error[:300])
        except Exception:
            pass
        return True

    def set_turn_model(self, agent: str, model: str, effort: str | None = None) -> None:
        """Run `agent`'s next turns on this model until clear_turn_model --
        for the supervisor's memory turns (distill, review, retro) on a
        runtime that switches model inside a conversation."""
        if not hasattr(self, "_turn_models"):
            self._turn_models = {}
        self._turn_models[agent] = (model, effort)

    def clear_turn_model(self, agent: str) -> None:
        getattr(self, "_turn_models", {}).pop(agent, None)

    def reset(self, agent: str | None = None) -> None:
        """Forget stored conversations so the next wake starts fresh.

        The id is retired, not discarded. Dropping it is what `--cycle-all`
        did: conversations.json was observed shrinking from five agents to two
        to one across a single run, after which `python -m ateam.session
        <agent>` found nobody -- which is precisely the failure the base class
        exists to prevent ("the SDK runner once wrote its sessions into the
        CLI's conversation store without recording their ids, so they existed
        but nobody could find them"). Anything that reverse-maps a
        conversation id back to an agent -- audit attribution, containment --
        fails open for a cycled agent otherwise, silently.
        """
        convs = self.conversations()
        retiring = (list(convs.items()) if agent is None
                    else [(agent, convs[agent])] if agent in convs else [])
        if retiring:
            try:
                self.retired_path.parent.mkdir(parents=True, exist_ok=True)
                with self.retired_path.open("a", encoding="utf-8") as f:
                    for name, cid in retiring:
                        f.write(json.dumps({
                            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "agent": name, "conversation": cid}) + "\n")
            except OSError:
                pass            # bookkeeping must not block the reset
        convs = {} if agent is None else {k: v for k, v in convs.items()
                                          if k != agent}
        self.conversations_path.parent.mkdir(parents=True, exist_ok=True)
        self.conversations_path.write_text(
            json.dumps(convs, indent=2, sort_keys=True))
        origin.forget(self.team_dir, agent)

    def retired_conversations(self) -> list[dict]:
        """Every conversation this team has cycled, oldest first."""
        try:
            text = self.retired_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        out = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
        return out

    def agent_for_conversation(self, conv_id: str) -> str | None:
        """Which agent a conversation id belongs to, live or retired.

        Attribution must survive a cycle. A host that hands back a
        conversation id and asks whose it is gets an answer for an agent that
        was cycled an hour ago, rather than None and a guess.
        """
        if not conv_id:
            return None
        for agent, cid in self.conversations().items():
            if cid == conv_id:
                return agent
        for rec in reversed(self.retired_conversations()):
            if rec.get("conversation") == conv_id:
                return rec.get("agent")
        return None

    def recycle_agent(self, agent: str, reason: str = "") -> None:
        """Explicitly terminate and recycle an agent session. Default calls reset."""
        self.reset(agent)

    def sync_roster(self, roster_doc: dict | None = None) -> None:
        """Sync running agent configurations with an updated roster document. Default is a no-op."""

    @abstractmethod
    def wake(self, agent: str, message: str) -> str:
        """Run `agent` against `message` and return whatever it said.

        Blocks until the turn finishes. **Detecting completion is the
        requirement; reading the reply is not.** The returned text is for
        logging only — anything the agent wants a teammate or the user to see,
        it sends over the bus itself, which is what lets one wake cascade into
        the next.

        A runner on a host that returns no transcript should return an empty
        string once the turn has genuinely ended. Do not invent a reply, and
        do not return "[error: ...]" for a turn that merely produced no
        readable text: that string means failure, the supervisor records it as
        one, and `with_retry` may re-run a turn that already succeeded.

        **Bind the agent's identity before the work is delivered, not after.**
        Where a session is created here, call `remember_conversation` between
        creating it and sending the message. Anything keyed on "which agent is
        this conversation" — an audit hook, a permission policy, a workspace
        grant — can only bind once that mapping exists, so registering after
        the turn leaves a hole exactly one turn wide, and the first turn is the
        longest one an agent ever takes: it carries the brief and does the most
        exploring. Measured on a host that binds policy this way: the same read
        was allowed while the conversation was unregistered and denied once it
        was registered, and none of those calls reached the audit log.

        Some hosts assign the conversation id only when the turn returns, and
        then this is not available. Bind identity another way — one server
        mount per agent, or an environment variable on the process — and say so
        with the capability flags rather than leaving the caller to assume.

        Errors should be returned as text starting with "[error:", not raised;
        a supervisor must survive one agent failing.

        **Where the agent's words go.** Nothing reads this return value for
        content. Retrospective answers reach the retro through the
        `record_retro` tool and reviews through `record_review`, both served
        by the bus MCP server -- so a host must mount ateam's MCP servers
        for its agents, or those records are never written and a retro on
        that host reports every section missing. That is a mount that is
        absent, not a runner that returned "".
        """

    def close(self) -> None:
        """Release resources (sessions, subprocesses). Default is a no-op."""
        if getattr(self, "_observer", None) is not None:
            try:
                self._observer.close()
            except Exception:
                pass


CAPABILITIES = ("supports_audit", "supports_containment",
                "supports_capability_scoping")


_MODEL_CACHE: dict[str, tuple[float, list | None]] = {}


def team_runner(team_dir=None, runner_flag: str | None = None) -> tuple[str, dict, str]:
    """(spec, config, source): the runner this team runs on, and from where.

    --runner, else the roster's "supervisor" block, else ATEAM_RUNNER,
    else the default. The roster beats the environment because the
    environment belongs to whoever started the process, and the roster
    belongs to the team. The config travels with the runner: the roster's
    runner_config when it gives one for that runner; the environment's only
    when it was set for the same runner.

    The one resolver. The supervisor's own start-up used it, and everything
    that only asked about the runner -- which models it offers, for the
    chat app's picker, Record.models(), doctor and `ateam.models` --
    read the environment instead, so from any process without the
    launcher's exports they described the default runner, or nothing.
    """
    block = {}
    if team_dir is not None:
        try:
            doc = json.loads((Path(team_dir) / "roster.json").read_text(encoding="utf-8"))
            block = doc.get("supervisor") if isinstance(doc, dict) else None
            block = block if isinstance(block, dict) else {}
        except (OSError, ValueError):
            block = {}
    from . import host_config
    block = host_config.supervisor_block(block)     # ATEAM_HOST_CONFIG over the roster
    env_spec = os.environ.get("ATEAM_RUNNER")

    def env_config() -> dict:
        try:
            c = json.loads(os.environ.get("ATEAM_RUNNER_CONFIG") or "{}")
        except ValueError:
            return {}
        return c if isinstance(c, dict) else {}

    if runner_flag:
        spec, source = runner_flag, "--runner"
    elif block.get("runner"):
        spec, source = str(block["runner"]), "roster"
    else:
        return (env_spec or DEFAULT_RUNNER, env_config(),
                "ATEAM_RUNNER" if env_spec else "default")
    if "runner_config" in block and spec == block.get("runner"):
        config = block["runner_config"] if isinstance(block["runner_config"], dict) else {}
    elif spec == env_spec:
        config = env_config()
    else:
        config = {}
    return spec, config, source


def _resolve(spec, config, team_dir):
    if spec is None and team_dir is not None:
        spec, team_config, _ = team_runner(team_dir)
        return spec, config if config is not None else team_config
    return spec, config


def runner_class(spec: str | None = None, team_dir=None):
    """The configured runner's class, without constructing it (or None)."""
    spec, _ = _resolve(spec, None, team_dir)
    spec = spec or os.environ.get("ATEAM_RUNNER") or DEFAULT_RUNNER
    try:
        mod_name, _, cls_name = current_spec(spec).partition(":")
        cls = getattr(importlib.import_module(mod_name), cls_name)
        return cls if isinstance(cls, type) and issubclass(cls, Runner) else None
    except Exception:
        return None


def list_models(spec: str | None = None, config: dict | None = None,
                max_age: float = 600, team_dir=None) -> list[dict] | None:
    """The configured runner's models (see Runner.list_models), cached for
    `max_age` seconds: the CLI fetches its list over the network. With
    `team_dir` and no `spec`, the team's runner (team_runner), and each model
    carries what is known of its quota and cost (ateam.quota)."""
    if os.environ.get("ATEAM_MODEL_CHECK", "1").strip().lower() in ("0", "false", "no", "off"):
        return None                 # asked not to query the runtime
    spec, config = _resolve(spec, config, team_dir)
    spec = spec or os.environ.get("ATEAM_RUNNER") or DEFAULT_RUNNER
    if config is None:
        try:
            config = json.loads(os.environ.get("ATEAM_RUNNER_CONFIG") or "{}")
        except ValueError:
            config = {}
    key = spec + json.dumps(config, sort_keys=True, default=str)
    hit = _MODEL_CACHE.get(key)
    cls = runner_class(spec)
    if hit and time.monotonic() - hit[0] < max_age:
        models = hit[1]
    else:
        try:
            models = cls.list_models(config) if cls else None
        except Exception:
            models = None
        _MODEL_CACHE[key] = (time.monotonic(), models)
    if team_dir is None:
        return models
    # Quota is read fresh: it changes turn by turn, the listing does not.
    from . import quota
    return quota.annotate(models, team_dir, getattr(cls, "label", None))


def model_available(model: str | None, effort: str | None = None,
                    spec: str | None = None, team_dir=None) -> bool | None:
    """Can the configured runner -- the team's, given `team_dir` -- run
    (model, effort)? None if it cannot say, or if no model is chosen (the
    runner's default)."""
    if not model:
        return None
    spec, config = _resolve(spec, None, team_dir)
    models = list_models(spec, config)
    if models is None:
        return None
    cls = runner_class(spec)
    wanted = cls.model_id(model, effort) if cls else model
    # A runtime may list effort-qualified ids ("gemini-3.8-flash-high") and
    # still accept the family name, with its default effort.
    efforts = ("minimal", "low", "medium", "high", "xhigh", "max")
    return any(m["id"] == wanted or (m["id"].startswith(wanted + "-")
                                     and m["id"][len(wanted) + 1:] in efforts)
               for m in models)


def capabilities(spec: str | None = None, team_dir=None) -> dict:
    """What the configured runner declares, without constructing it.

    Returns each flag as True, False, or None for "could not tell" -- the
    third state is the point. The obvious version of this, calling load(spec)
    inside `except Exception`, does not survive contact with the loader:
    load() signals every misconfiguration with SystemExit, which is a
    BaseException and passes straight through. A grader that wrapped it that
    way exited 1 with no score at all when ATEAM_RUNNER named a runner whose
    constructor complained -- turning a tool that reports blindness honestly
    into one that refuses to grade, which is a worse failure than the one it
    was written to fix.

    Reading the class attribute also avoids building a client, opening a
    session or requiring an API key to answer a question about a declaration.
    """
    spec, _ = _resolve(spec, None, team_dir)
    spec = spec or os.environ.get("ATEAM_RUNNER") or DEFAULT_RUNNER
    out = {"spec": spec, "error": None}
    out.update({flag: None for flag in CAPABILITIES})
    try:
        if ":" not in spec:
            raise ValueError(f"expected 'module:Class', got {spec!r}")
        mod_name, _, cls_name = current_spec(spec).partition(":")
        cls = getattr(importlib.import_module(mod_name), cls_name)
        if not isinstance(cls, type) or not issubclass(cls, Runner):
            raise TypeError(f"{spec} is not an ateam.runner.Runner subclass")
        for flag in CAPABILITIES:
            value = getattr(cls, flag, None)
            # A property object on the class (MixedRunner computes its flags
            # per agent) cannot be read without an instance. Unknown, not False.
            out[flag] = bool(value) if isinstance(value, bool) else None
    except BaseException as e:      # noqa: BLE001 - SystemExit included, deliberately
        out["error"] = f"could not inspect runner {spec!r}: {type(e).__name__}: {e}"
    return out


def load(spec: str | None = None, config: dict | None = None) -> Runner:
    """Instantiate the configured runner. Fails loudly on misconfiguration."""
    spec = spec or os.environ.get("ATEAM_RUNNER") or DEFAULT_RUNNER
    if config is None:
        raw = os.environ.get("ATEAM_RUNNER_CONFIG", "")
        try:
            config = json.loads(raw) if raw else {}
        except json.JSONDecodeError as e:
            raise SystemExit(f"ATEAM_RUNNER_CONFIG is not valid JSON: {e}")
    if ":" not in spec:
        raise SystemExit(f"ATEAM_RUNNER must be 'module:Class', got {spec!r}")
    mod_name, _, cls_name = current_spec(spec).partition(":")
    try:
        cls = getattr(importlib.import_module(mod_name), cls_name)
    except (ImportError, AttributeError) as e:
        hint = ""
        if isinstance(e, ImportError) and "google" in str(e):
            hint = ("; this runner needs the Antigravity SDK, which is optional: "
                    "pip install \"a-team[sdk]\" (or pip install -e \".[sdk]\" in a checkout)")
        raise SystemExit(f"cannot load runner {spec!r}: {e}{hint}")
    if not issubclass(cls, Runner):
        raise SystemExit(f"{spec} is not an ateam.runner.Runner subclass")
    return cls(config)


# --- the runner-generic CLI ------------------------------------------------
#
#     python -m ateam.runner reset [--no-distill] [--force] AGENT
#     python -m ateam.runner sessions
#     python -m ateam.runner render AGENT
#     python -m ateam.runner env AGENT
#
# reset is the operator's escape hatch for a conversation too large to load:
# distilling needs a turn on that conversation, and a context that big cannot
# take one, so reset --no-distill retires it directly. It writes the same
# retired row Runner.reset does, so attribution survives -- the id is retired,
# not discarded.

def _cli_team_dir(flag: str | None) -> Path:
    """Same precedence transport, session and supervisor use: flag, then env,
    then scope. One team, one answer."""
    if flag:
        return Path(flag)
    from . import scope
    return scope.team_dir(None)


def _cli_agents(team_dir: Path) -> list[str]:
    from . import roster as roster_lib
    try:
        doc = roster_lib.load(team_dir / "roster.json")
    except Exception:
        return []
    return [a["name"] for a in doc.get("agents", [])]


def _inflight(team_dir: Path) -> dict:
    try:
        doc = json.loads((team_dir / "inflight.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _cli_runner(team_dir: Path) -> "Runner":
    """The runner this team runs on, resolved from the roster (not just the
    environment), so `render`/`env`/`sessions` describe what a turn would
    actually use."""
    spec, config, _ = team_runner(team_dir)
    return load(spec, config)


#: Parts of an environment variable's name that mark its value a secret.
#: The runners already name the keys that run agents (RUNNER_KEYS below);
#: this covers those and whatever else the supervisor was started with --
#: `env` is for inspecting what a host is handed, not for dumping a key.
#: qa's case found the first list too narrow: GPG_PASSPHRASE, AWS_SESSION,
#: AUTHORIZATION and COOKIE all name a secret without saying KEY or TOKEN.
SECRET_NAME_PARTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
                     "PASS", "CREDENTIAL", "AUTH", "COOKIE", "PRIVATE",
                     "SESSION")

#: Shown in place of a secret's value, so `env` still says the name is set.
REDACTED = "<redacted>"

#: A value with credentials inside a URL -- `scheme://user:pass@host`. No
#: name part catches DATABASE_URL, so the value's shape is checked too. The
#: user may be empty (`redis://:pass@host`).
_URL_CREDS = re.compile(r"^\w+://[^/@\s]*:[^/@\s]+@")

#: The keys that run agents, by the runners' own lists (ateam.runner_acp,
#: runner_claude, runner_codex). They all match SECRET_NAME_PARTS, but kept
#: here so a reader can see the set this guard was written for.
RUNNER_KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN",
               "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
               "CLAUDE_CODE_OAUTH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY",
               "GOOGLE_GENERATIVE_AI_API_KEY", "XAI_API_KEY",
               "OPENROUTER_API_KEY", "OPENCODE_API_KEY", "GROQ_API_KEY",
               "MISTRAL_API_KEY", "DEEPSEEK_API_KEY")


def is_secret_name(name: str) -> bool:
    """Whether an environment variable's *name* marks its value a secret."""
    upper = name.upper()
    return any(part in upper for part in SECRET_NAME_PARTS)


def looks_secret_value(value) -> bool:
    """Whether a value itself carries a credential, whatever its name.

    Only the case a name cannot catch and that is common on a real host: a
    URL with `user:pass@` in it (DATABASE_URL, REDIS_URL, ...). Everything
    else is judged by name, so a long random value with an innocent name is
    not our business to guess at.
    """
    return isinstance(value, str) and bool(_URL_CREDS.match(value))


def redact_env(env: dict) -> dict:
    """`env` with the values of secret-looking names replaced by REDACTED.

    The environment a host runner is handed is the supervisor's environment
    (runner_host._env), which carries the keys that run the agents. `env`
    prints that so an operator can see what a turn gets, and must not turn a
    listing into a key dump: the name stays, the value does not. A value
    with an embedded credential (a URL's `user:pass@`) is redacted even when
    its name says nothing, so DATABASE_URL does not slip through.
    """
    return {k: (REDACTED if is_secret_name(k) or looks_secret_value(v) else v)
            for k, v in env.items()}



def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(
        prog="ateam.runner",
        description="Inspect and reset the team's runner and conversations")
    ap.add_argument("--team-dir", default=None)
    sub = ap.add_subparsers(dest="command", required=True)

    p_reset = sub.add_parser(
        "reset", help="Retire an agent's conversation so the next wake starts fresh")
    p_reset.add_argument("agent")
    p_reset.add_argument("--no-distill", action="store_true",
                         help="Retire without a distill turn (for a conversation "
                              "too large to load). Required: a reset with a distill "
                              "turn is the supervisor's cycle.")
    p_reset.add_argument("--force", action="store_true",
                         help="Retire even while the agent has a turn in flight")

    sub.add_parser("sessions", help="Each agent's conversation id")

    p_render = sub.add_parser(
        "render", help="The command the runner would start an agent with")
    p_render.add_argument("agent")

    p_env = sub.add_parser(
        "env", help="The environment the runner would start an agent with")
    p_env.add_argument("agent")

    args = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    team_dir = _cli_team_dir(args.team_dir)
    # The runner reads its team from ATEAM_TEAM_DIR (Runner.team_dir), so the
    # resolved path must be exported or --team-dir is ignored downstream.
    os.environ["ATEAM_TEAM_DIR"] = str(team_dir)
    agents = _cli_agents(team_dir)

    if args.command == "sessions":
        r = _cli_runner(team_dir)
        convs = r.conversations()
        for agent in agents:
            cid = convs.get(agent)
            print(f"{agent}\t{cid or '(none)'}")
        return 0

    if args.command in ("render", "env"):
        if args.agent not in agents:
            sys.exit(f"unknown agent {args.agent!r}; roster at "
                     f"{team_dir / 'roster.json'} has: {', '.join(agents) or 'nobody'}")
        r = _cli_runner(team_dir)
        launch = r.launch(args.agent)
        if launch is None:
            sys.exit(f"the {r.label} runner runs turns in-process and has no "
                     f"command line to show")
        if args.command == "render":
            print(json.dumps({"command": launch["command"],
                              "deliver": launch.get("deliver", [])}, indent=2))
        else:
            print(json.dumps(redact_env(launch["env"]), indent=2, sort_keys=True))
        return 0

    # reset
    agent = args.agent
    if agent not in agents:
        sys.exit(f"unknown agent {agent!r}; roster at {team_dir / 'roster.json'} "
                 f"has: {', '.join(agents) or 'nobody'}")
    if not args.no_distill:
        # A plain reset would need a distill turn first; that is `cycle`, and
        # it lives in the supervisor. Point at it rather than silently
        # dropping the learnings this command was meant to save.
        sys.exit("reset requires --no-distill (a distill turn is a supervisor "
                 "operation: use `ateam cli --cycle AGENT` to distill first)")
    turn = _inflight(team_dir).get(agent)
    if isinstance(turn, dict) and not args.force:
        since = turn.get("ts", "?")
        sys.exit(f"{agent} has a turn in flight (since {since}); retry with "
                 f"--force to retire its conversation anyway")
    # Through the team's runner, so what a runner does on retiring (a host's
    # archive verb) happens here too; the retired row is Runner.reset's.
    r = _cli_runner(team_dir)
    cid = r.conversation_id(agent)
    if cid is not None:
        r.reset(agent)
    if cid is None:
        print(f"{agent}: no live conversation to retire")
    else:
        print(f"{agent}: retired conversation {cid}")
    return 0


if __name__ == "__main__":
    # Run via the real module, not this __main__ copy: `python -m ateam.runner`
    # would otherwise hold a second Runner class, and every subclass imported
    # by name (runner_acp, runner_host, ...) would fail issubclass against it.
    from .runner import main as _main
    sys.exit(_main())

