"""Run different teammates on different runtimes, chosen per agent.

The two runtimes are not ranked — they trade against each other, and which
trade is right depends on the role:

- The SDK reaches only the models your Gemini API key can reach, but it
  enforces `tools_off` for real (an agent without a tool cannot talk itself
  into using it) and supports hooks.
- The agy CLI routes through Antigravity's backend, so it reaches models the
  API key cannot — claude-opus-4-6-thinking, claude-sonnet-4-6,
  gemini-3.1-pro-high — at the cost of tool restrictions being advisory.

That asymmetry is the point. A reviewer benefits far more from a stronger model
than an implementer does, and it runs once per feature rather than many times,
so paying for capability exactly there is cheap. Meanwhile implementers keep
capability-enforced roles, which is what stops them doing each other's jobs.

Per agent in roster.json:

    {"name": "qa", "runner": "ateam.runner_agy:AgyRunner",
     "model": "claude-opus-4-6-thinking"}

Agents with no "runner" use the default (ATEAM_MIXED_DEFAULT, or the SDK).
Sub-runners are built lazily and cached, so a runtime nobody uses is never
started — which matters because SdkRunner spins up an event loop thread.
"""
import os

from . import roster as roster_lib
from .runner import Runner
from .runner import load as load_runner

DEFAULT_SUB = "ateam.runner_sdk:SdkRunner"


class MixedRunner(Runner):
    label = "mixed"

    def __init__(self, config=None, observer=None):
        super().__init__(config, observer=observer)
        self.default_spec = (self.config.get("default")
                             or os.environ.get("ATEAM_MIXED_DEFAULT")
                             or DEFAULT_SUB)
        roster = roster_lib.load(self.team_dir / "roster.json")
        self._specs = {a["name"]: a for a in roster["agents"]}
        self._subs: dict[str, Runner] = {}

    def runner_spec(self, agent: str) -> str:
        return self._specs.get(agent, {}).get("runner") or self.default_spec

    @property
    def supports_audit(self) -> bool:
        """True only if EVERY sub-runner audits.

        A mixed team is as observable as its least observable member: one
        un-audited agent makes the log an incomplete account of what the team
        did, and an incomplete account presented as a complete one is worse
        than no account at all.
        """
        return all(self._sub(a).supports_audit for a in self._specs)

    @property
    def supports_containment(self) -> bool:
        """True only if EVERY sub-runner confines agents — one uncontained
        agent can read whatever the others are denied."""
        return all(self._sub(a).supports_containment for a in self._specs)

    @property
    def supports_capability_scoping(self) -> bool:
        """True only if EVERY sub-runner withholds the schemas it is told to.

        Weaker than the others look: an agent whose tools_off is unenforced
        can do the thing the roster says it cannot, and the roster is what
        every other agent reads to decide who to ask.
        """
        return all(self._sub(a).supports_capability_scoping for a in self._specs)

    def records_calls_for(self, agent: str) -> bool:
        """Whether this agent's runner records its tool calls itself."""
        try:
            return bool(self._sub(agent).records_calls)
        except Exception:
            return False

    def capability_report(self) -> dict:
        """Per-agent flags, so a mixed team can say exactly who is covered."""
        return {a: {"runner": self.runner_spec(a),
                    "supports_audit": self._sub(a).supports_audit,
                    "supports_containment": self._sub(a).supports_containment,
                    "supports_capability_scoping":
                        self._sub(a).supports_capability_scoping}
                for a in self._specs}

    def _sub(self, agent: str) -> Runner:
        spec = self.runner_spec(agent)
        if spec not in self._subs:
            # load() fails loudly on a bad spec, which is what we want: a typo
            # in a roster should not silently downgrade an agent's runtime.
            sub = load_runner(spec, (self.config.get("runners") or {}).get(spec))
            sub.observer = self.observer      # one accounting stream, not two
            # ... and what the supervisor says of a turn is the turn's,
            # whichever runner has it: its trigger is what makes it priority.
            sub.turn_meta = self.turn_meta
            self._subs[spec] = sub
        return self._subs[spec]

    def wake(self, agent: str, message: str) -> str:
        return self._sub(agent).wake(agent, message)

    def cool_down(self, agent: str, error: str) -> bool:
        return self._sub(agent).cool_down(agent, error)

    def ran_on(self, agent: str) -> str | None:
        return self._sub(agent).ran_on(agent)

    def read_quota(self):
        """Every runtime that can be asked, as one list of limits."""
        from . import quota
        found, asked = [], False
        for spec in dict.fromkeys(self.runner_spec(a) for a in self._specs):
            sub = self._sub(next(a for a in self._specs if self.runner_spec(a) == spec))
            doc = sub.read_quota()
            if doc is not None:
                asked = True
                found += quota.parse(doc, type(sub).list_models(sub.config) or [])
        return found if asked else None

    def cancel(self, handle: dict) -> None:
        """Mixed runs each turn on its own thread and the sub-runner's wake, so
        the turn is the sub-runner's to stop. A runner with no way of stopping
        one only discards it, which is what the base class does here too."""
        super().cancel(handle)
        agent = handle.get("agent")
        if agent:
            self._sub(agent).cancel({"agent": agent})

    def close(self) -> None:
        for sub in self._subs.values():
            try:
                sub.close()
            except Exception:
                pass
        self._subs.clear()
        super().close()
