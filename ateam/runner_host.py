"""Runner for a host that owns the agent loop: start, deliver, and a stop hook.

The two shipped runners either own the model loop (runner_sdk) or drive a CLI
whose turn is a subprocess that returns when the turn does (runner_agy). A
hosted IDE or agent runtime offers neither. What it offers is narrower, and
the same everywhere we have looked: a command that *starts* a conversation, a
command that *delivers* a message into one, and a hook the host runs when a
turn ends. The reply text is not retrievable, and nothing blocks. A team ran
for three weeks on a 462-line runner written against exactly that surface,
and every supervisor fix had to be carried on top of it. This is that runner,
upstream, configured rather than written:

    ATEAM_RUNNER=ateam.runner_host:HostRunner
    ATEAM_RUNNER_CONFIG='{
      "start":   ["host", "new", "--agent", "{agent}", "--model", "{model}", "--prompt", "{prompt}"],
      "deliver": ["host", "send", "--conversation", "{conversation}", "--message", "{message}"],
      "cancel":  ["host", "cancel", "{conversation}"],
      "start_id_path": "conversation_id",
      "signal_dir": "~/host/turn-signals",
      "timeout": 900,
      "model_map": {"coder": "fast-model", "*": "default-model"}
    }'

`timeout` bounds a turn, the primer turn included -- a host that initialises
its tool servers synchronously spends that on the first turn. `start_timeout`
(default 120 s) bounds only the start/deliver/cancel commands themselves.

`start` must print JSON (or, with "start_id_path": "stdout", just the id); the
conversation id is read from it at `start_id_path`, a dotted path. `deliver`
takes the message as its own argv element, never interpolated into a shell
string -- or on stdin, with "deliver_stdin": true, for hosts that cap
argument length. The host's stop hook (`python -m ateam.hook_stop` is a
generic one) appends one line to
<signal_dir>/<conversation>.jsonl when a turn ends; a line that is JSON may
carry "error", token counts ("input_tokens", "output_tokens",
"total_tokens", "cache_read_tokens", and "context_tokens" -- how full the
window is, which auto-cycle prefers when present), and the "model" that
actually ran the turn; each is recorded when present.

## Two-phase start

A conversation is created with a content-free primer, registered in
conversations.json, and only then given the brief and the first message. The
turn that carries the brief is the longest an agent ever takes, and anything
keyed on "which agent is this conversation" -- an audit hook, a policy, a
grant -- can only bind once the id is known. Started with the real message,
that whole first turn ran unattributed. A host that cannot start a
conversation without a prompt gets the primer as that prompt.

## Completion is a count, never a wait on a marker

The turn is over when the signal file has more lines than it had when the
message was delivered. Not "when the file appears" and not delete-then-wait:
a previous turn's line can land after the delete, and the runner would then
schedule into an agent still working.

## A delivery that was never confirmed

A `deliver` command that exits nonzero did not deliver: the turn fails and
its mail goes back. One that is still running after `start_timeout` says
neither. The host may have the message and be working on it, and sending the
mail again gave the agent the same job a second and third time. (Nor does a
request that got no answer: see "Requests instead of commands".) So the turn
is taken as begun: the stop hook ends it as usual, and if no line comes, the
turn's own timeout sends `cancel` before the mail goes back. It is logged as
a `host_deliver_unconfirmed` event.

## A reply the stop hook never reports

Some hosts fire the stop hook only when every background command has
ended. A model that started one (a run_command waiting on stdin), sent its
final reply and stopped left the turn open until the timeout, which then
cancelled it and redelivered its mail: seven false failures in two days on
one team. The fix belongs in the host's hook; until then, "idle_finish"
lets the runner see it:

    "idle_finish": {"last_step": ["host", "last-step", "{conversation}"],
                    "after": 120, "every": 15}

`last_step` prints the conversation's latest step as JSON: {"kind":
"reply"} for the model's final text, with "tool_calls" (a count or a list)
if it made any. When the same final reply with no tool calls has been the
latest step for `after` seconds and no signal line has come, the turn is
taken as ended: `cancel` is sent to stop what was left running, and the
turn is recorded with "ended_by": "idle_reply". The line the hook writes
later for that turn is not counted as one of the host's own turns.

## A turn that outlives its deadline but not its work

`timeout` is a wall-clock bound, and a long turn that is plainly still
working -- a build writing files, a test run -- hits it and is cancelled and
reported as a failure, seven of them in two days on one team. A host that can
say "the turn is still working" lets the runner hear it:

    "activity": {"glob": "work/**/*"},   # newest mtime moved (team-relative)
    "activity_cap": 3600

or, for a host that reports it directly,

    "activity": {"command": ["host", "is-busy", "{conversation}"]},
    "activity_cap": 3600

When a turn reaches its deadline the probe is consulted: the glob's newest
matching file (relative patterns are taken under the team directory) must have
a *different* mtime than at the previous look, or the command must exit 0. On
fresh activity the turn is given another `timeout` seconds -- and no more -- so
a turn whose work keeps changing runs to `activity_cap` seconds from its start
and no further, and one whose work has stopped ends at the next deadline as
before. The cap, not the clock, is what guarantees termination; the probe only
decides whether the turn has earned the next interval.

Two things a glob probe cannot tell apart, worth knowing before pointing it at
a shared directory: *any* change to the newest match is activity, including the
file being *deleted* -- absence, not growth, can hold a turn open -- and a
pattern under the team directory sees the whole team's writes, so another
agent's files moving extends this turn too. Scope the pattern to this turn's
own output when that matters (a per-conversation directory), or use a command
probe, which is asked about the turn's own `{conversation}`.

With no probe, or a cap no larger than `timeout`, nothing changes: the turn
times out exactly as it did. A probe that cannot run (a missing glob, a command
that errors) is not activity, and is logged as a `host_activity` event the
first time it fails.

## Requests instead of commands

A host with a service of its own on this machine can be asked over HTTPS,
without launching a command each time: "transport" describes each operation
as a request, and any of them can stay a command. See ateam.host_http.

## Optional verbs

Every custom host needs the same few operations beyond start and deliver,
so they are optional commands here too, each skipped when not configured.
Each gets JSON on stdin and a fresh environment like start's:

    "verbs": {
      "list_models": ["host", "models"],         # nothing in; a JSON list of ids out
      "title":       ["host", "title"],          # {"conversation", "agent", "title"}
      "archive":     ["host", "archive"],        # {"conversation", "agent"}: retired
      "mark_read":   ["host", "mark-read"],      # {"conversation", "agent"}: after a
                                                 # turn that did not message the operator
      "quota":       ["host", "quota"],          # nothing in; what is left, as
                                                 # ateam.quota.parse reads it
      "judge":       ["host", "judge"]           # {"prompt", "model"} in; text out
    }

`title` is sent once a conversation is registered (`"title_format"`,
default "{agent} ({team})"), `archive` when it is retired, so a host's own
list of conversations matches the team's. `list_models` feeds model choice
like any runner's listing. `judge` lets recall, triggers and predictions be
judged by the host's own model with `"judge_via": "runner"`, with no second
API key. A verb that fails is logged and the turn goes on.

## Capabilities

All False unless the configuration says otherwise, under "capabilities".
This runner cannot see the host's tool calls, confine its agents, or withhold
a tool schema; a host that does any of that through its own hooks can say so
here, and nothing downstream will assume it otherwise.
"""
import glob
import json
import os
import subprocess
import time
from pathlib import Path

from . import host_http
from .runner import Runner

PRIMER = ("This session was created by the team supervisor. Nothing is "
          "being asked of you yet; your brief and first task follow.")


VERBS = ("list_models", "title", "archive", "mark_read", "judge", "activity", "quota")


def run_verb(argv: list[str], payload: dict | None, timeout: float = 120, env=None) -> str:
    """Run one verb command with `payload` as JSON on stdin; its stdout."""
    try:
        r = subprocess.run(argv, input=json.dumps(payload) if payload is not None else "",
                           capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"{argv[0]}: {e}") from None
    if r.returncode != 0:
        raise RuntimeError(f"{argv[0]} exited {r.returncode}: {(r.stderr or '').strip()[:300]}")
    return (r.stdout or "").strip()


class HostRunner(Runner):
    label = "host"
    resumable = True

    def __init__(self, config=None, observer=None):
        super().__init__(config, observer=observer)
        c = self.config
        self.start_argv = list(c.get("start") or [])
        self.deliver_argv = list(c.get("deliver") or [])
        self.cancel_argv = list(c.get("cancel") or [])
        self.deliver_stdin = bool(c.get("deliver_stdin", False))
        self.start_id_path = c.get("start_id_path", "conversation_id")
        self.signal_dir = Path(c["signal_dir"]).expanduser() if c.get("signal_dir") else None
        self.signal_suffix = c.get("signal_suffix", ".jsonl")
        self.timeout = float(c.get("timeout", 900))
        self.start_timeout = float(c.get("start_timeout", 120))
        self.poll_seconds = float(c.get("poll_seconds", 0.5))
        self.primer = c.get("primer") or PRIMER
        self.model_map = dict(c.get("model_map") or {})
        self.http = self._transport(c)
        self.extra_env = dict(c.get("env") or {})
        caps = c.get("capabilities") or {}
        self.supports_audit = bool(caps.get("supports_audit", False))
        self.supports_containment = bool(caps.get("supports_containment", False))
        self.supports_capability_scoping = bool(caps.get("supports_capability_scoping", False))
        # A host whose deliver command can carry the model for that turn says so.
        self.switches_model_in_conversation = bool(caps.get("switches_model_in_conversation", False))
        self.inbox_pull = bool(c.get("inbox_pull", False))
        self.verbs = {k: list(v) for k, v in (c.get("verbs") or {}).items()
                      if k in VERBS and isinstance(v, list) and v}
        self.title_format = c.get("title_format") or "{agent} ({team})"
        idle = c.get("idle_finish") or {}
        self.idle_argv = list(idle.get("last_step") or []) if isinstance(idle, dict) else []
        self.idle_after = float(idle.get("after", 120)) if isinstance(idle, dict) else 120.0
        self.idle_every = float(idle.get("every", 15)) if isinstance(idle, dict) else 15.0
        # A turn that is still making progress should not be cut off at the
        # deadline. `activity` names a probe -- a glob whose newest mtime
        # moving, or a command that exits 0 -- that says the turn is still
        # working; each time the deadline arrives with fresh activity the turn
        # is given another `timeout` seconds, never past `activity_cap` from
        # the turn's start. The cap is the only bound: absent a probe, or with
        # a cap no larger than `timeout`, nothing extends and the turn ends as
        # before. See "A turn that outlives its deadline but not its work".
        act = c.get("activity") or {}
        self.activity_glob = act.get("glob") if isinstance(act, dict) else None
        self.activity_argv = list(act.get("command") or []) if isinstance(act, dict) else []
        self.activity_cap = (float(c.get("activity_cap", self.timeout))
                             if (self.activity_glob or self.activity_argv) else self.timeout)
        # Signal lines still to come for turns ended by idle_finish.
        self._late: dict[str, int] = {}
        # A host that compacts its own conversations should not have them
        # reset: "distill_only" (see config.AUTO_CYCLE_MODE).
        self.auto_cycle_mode = c.get("auto_cycle_mode")
        # Signal lines accounted for, per conversation. Persisted, so a
        # restart knows where it left off: the first version started empty
        # and the first begin() after a restart read every historical line
        # as a turn the operator had just taken -- 442 phantom turn events
        # in one restart, all stamped with the current time, which the
        # review gate then counted as the author having worked. A
        # conversation seen for the first time with no watermark is seeded
        # at its current length: what happened before anyone was watching
        # is history, not news.
        self._seen: dict[str, int] = self._load_seen()
        missing = [k for k, v in (("start", self.start_argv or "start" in self.http),
                                  ("deliver", self.deliver_argv or "deliver" in self.http),
                                  ("signal_dir", self.signal_dir)) if not v]
        if missing:
            raise SystemExit(f"runner_host: ATEAM_RUNNER_CONFIG is missing "
                             f"{', '.join(missing)}; see the module docstring")

    @staticmethod
    def _transport(config: dict):
        """The host's own service ("transport", ateam.host_http), or {}."""
        if not config.get("transport"):
            return {}
        try:
            http = host_http.LocalHTTPS(config["transport"],
                                        timeout=float(config.get("start_timeout", 120)))
        except host_http.ConfigError as e:
            raise SystemExit(f"runner_host: {e}; see ateam.host_http") from None
        commands = {k for k in ("start", "deliver", "cancel") if config.get(k)}
        commands |= {k for k, v in (config.get("verbs") or {}).items() if v}
        twice = sorted(commands & set(http.operations))
        if twice:
            raise SystemExit(f"runner_host: {', '.join(twice)} is both a command and a "
                             f"request in \"transport\"; keep one")
        return http

    # --- host-facing -------------------------------------------------------

    def _spec(self, agent: str) -> dict:
        from . import roster as roster_lib
        try:
            for a in roster_lib.load(self.team_dir / "roster.json")["agents"]:
                if a["name"] == agent:
                    return a
        except Exception:
            pass
        return {}

    @classmethod
    def list_models(cls, config=None):
        """The host's own listing (the "list_models" verb), else the config's
        "models": a list of ids, or of {"id", "label"}."""
        argv = ((config or {}).get("verbs") or {}).get("list_models")
        raw = None
        if (((config or {}).get("transport") or {}).get("list_models")):
            try:
                raw = cls._transport(config).models()
            except (SystemExit, host_http.Refused, host_http.Unconfirmed):
                raw = None
        elif argv:
            try:
                out = run_verb(argv, None, timeout=float((config or {}).get("start_timeout", 120)))
                raw = json.loads(out) if out else None
            except (ValueError, RuntimeError):
                raw = None
        raw = raw if isinstance(raw, list) else (config or {}).get("models")
        if not raw:
            return None
        return [m if isinstance(m, dict) else {"id": str(m), "label": str(m)} for m in raw]

    def verb(self, name: str, payload: dict | None, agent: str = "") -> str | None:
        """Run an optional verb; its stdout, or None when it is not
        configured or failed (logged as a `host_verb` event)."""
        argv = self.verbs.get(name)
        if not argv and name not in self.http:
            return None
        try:
            if name in self.http:
                out = self.http.request(name, **(payload or {}), team_dir=str(self.team_dir))
                return out if isinstance(out, str) else json.dumps(out)
            return run_verb(self._fill(argv, agent=agent, **{k: str(v) for k, v in (payload or {}).items()
                                                              if k not in ("agent", "prompt")}),
                            payload, timeout=self.start_timeout, env=self._env(agent) if agent else None)
        except RuntimeError as e:
            try:
                self.observer.record_event("host_verb", verb=name, agent=agent, error=str(e)[:300])
            except Exception:
                pass
            return None

    def read_quota(self):
        out = self.verb("quota", None)
        try:
            return json.loads(out) if out else None
        except ValueError:
            return None

    def model_for(self, agent: str) -> str:
        """An operator override (ateam.models), else the roster, then the
        config's model_map, then its "*" default."""
        base = (self._spec(agent).get("model") or self.model_map.get(agent)
                or self.model_map.get("*") or "")
        return self.resolved_model(agent, base)[0] or ""

    def _brief(self, agent: str) -> str:
        from . import persona
        from . import roster as roster_lib
        try:
            agents = roster_lib.load(self.team_dir / "roster.json")["agents"]
        except Exception:
            agents = [{"name": agent, "role": ""}]
        shared = None
        try:
            from . import scope
            shared = scope.load().shared_dir()
        except Exception:
            pass
        return persona.brief(agent, agents, shared, team_dir=self.team_dir)

    def _fill(self, argv: list, **values) -> list:
        """Substitute placeholders element by element. Never a shell string."""
        out = []
        for a in argv:
            try:
                out.append(a.format(**values))
            except (KeyError, IndexError):
                out.append(a)
        return out

    def _env(self, agent: str) -> dict:
        return {**os.environ, **self.extra_env, "ATEAM_AGENT": agent,
                "ATEAM_TEAM_DIR": str(self.team_dir)}

    def launch(self, agent: str) -> dict | None:
        """The argv and env the host would be handed to start `agent`.

        Mirrors _start()'s argv (start_argv with the same placeholders filled)
        and _env(), without running anything. `deliver` is shown too, since
        that is the other half of what the host is given.
        """
        model, td = self.model_for(agent), str(self.team_dir)

        def shown(name, argv, **values):
            if name not in self.http:
                return self._fill(argv, agent=agent, model=model, **values)
            op = self.http.operations[name]
            return {"endpoint": op["endpoint"], "body": host_http.fill(
                op["body"], {"agent": agent, "model": model, "team_dir": td, **values})}

        return {"command": shown("start", self.start_argv, prompt=self.primer),
                "deliver": shown("deliver", self.deliver_argv,
                                 conversation="{conversation}", message=""),
                "env": self._env(agent)}

    @property
    def _seen_path(self) -> Path:
        return self.team_dir / "host_signals.json"

    def _load_seen(self) -> dict[str, int]:
        try:
            doc = json.loads(self._seen_path.read_text(encoding="utf-8"))
            return {k: int(v) for k, v in doc.items()} if isinstance(doc, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _save_seen(self) -> None:
        try:
            self._seen_path.parent.mkdir(parents=True, exist_ok=True)
            self._seen_path.write_text(json.dumps(self._seen, indent=2, sort_keys=True),
                                       encoding="utf-8")
        except OSError:
            pass

    def _watermark(self, conv: str, current: int) -> int:
        """Where counting starts for `conv`: the saved watermark, or -- on
        first sight -- the file as it is now."""
        if conv not in self._seen:
            self._seen[conv] = current
            self._save_seen()
        return self._seen[conv]

    def signal_path(self, conversation: str) -> Path:
        return self.signal_dir / f"{conversation}{self.signal_suffix}"

    @staticmethod
    def _lines(path: Path) -> list[str]:
        try:
            return [l for l in path.read_text(encoding="utf-8", errors="replace").splitlines()
                    if l.strip()]
        except OSError:
            return []

    def _read_id(self, stdout: str) -> str:
        text = stdout.strip()
        if self.start_id_path == "stdout":
            return text
        if self.start_id_path == "last_line":
            return text.splitlines()[-1].strip() if text else ""
        try:
            doc = json.loads(text)
        except ValueError:
            # The id may be on the last JSON line of chatty output.
            doc = None
            for line in reversed(text.splitlines()):
                try:
                    doc = json.loads(line)
                    break
                except ValueError:
                    continue
            if doc is None:
                return ""
        for key in self.start_id_path.split("."):
            if isinstance(doc, dict):
                doc = doc.get(key)
            else:
                return ""
        return str(doc) if doc else ""

    def _start(self, agent: str) -> str:
        if "start" in self.http:
            return self.http.start(agent=agent, model=self.model_for(agent),
                                   prompt=self.primer, team_dir=str(self.team_dir))
        argv = self._fill(self.start_argv, agent=agent, model=self.model_for(agent),
                          prompt=self.primer)
        r = subprocess.run(argv, capture_output=True, text=True,
                           timeout=self.start_timeout, env=self._env(agent))
        if r.returncode != 0:
            raise RuntimeError(f"start exited {r.returncode}: {(r.stderr or '').strip()[:300]}")
        conv = self._read_id(r.stdout or "")
        if not conv:
            raise RuntimeError(f"start printed no conversation id at "
                               f"{self.start_id_path!r}: {(r.stdout or '').strip()[:200]!r}")
        return conv

    def _deliver(self, agent: str, conversation: str, message: str) -> None:
        if "deliver" in self.http:
            self.http.request("deliver", agent=agent, conversation=conversation, message=message,
                              model=self.model_for(agent), team_dir=str(self.team_dir))
            return
        values = dict(agent=agent, conversation=conversation,
                      model=self.model_for(agent),
                      message="" if self.deliver_stdin else message)
        argv = self._fill(self.deliver_argv, **values)
        r = subprocess.run(argv, input=message if self.deliver_stdin else None,
                           capture_output=True, text=True, timeout=self.start_timeout,
                           env=self._env(agent))
        if r.returncode != 0:
            raise RuntimeError(f"deliver exited {r.returncode}: {(r.stderr or '').strip()[:300]}")

    def _cancel(self, agent: str, conversation: str) -> None:
        if "cancel" in self.http:
            try:
                self.http.request("cancel", agent=agent, conversation=conversation,
                                  team_dir=str(self.team_dir))
            except (host_http.Refused, host_http.Unconfirmed) as e:
                try:
                    self.observer.record_event("host_cancel", agent=agent, error=str(e)[:300])
                except Exception:
                    pass
            return
        if not self.cancel_argv:
            return
        try:
            subprocess.run(self._fill(self.cancel_argv, agent=agent, conversation=conversation),
                           capture_output=True, text=True, timeout=self.start_timeout,
                           env=self._env(agent))
        except (OSError, subprocess.SubprocessError):
            pass

    def _wait_lines(self, path: Path, more_than: int, timeout: float,
                    handle: dict | None = None) -> bool:
        """Wait for a new signal line, up to `timeout`; the primer turn's
        deadline is extended by the activity probe just as a delivered turn's
        is. `handle`, when given, carries that turn's probe state across
        deadline checks."""
        h = handle if handle is not None else {"started": time.time(), "timeout": timeout}
        while True:
            if len(self._lines(path)) > more_than:
                return True
            if time.time() < h.get("deadline", h["started"] + timeout):
                time.sleep(self.poll_seconds)
                continue
            # The clock ran out; only fresh activity, never the clock alone,
            # buys another interval.
            if not self._activity_extends(h):
                return False

    def _activity_probe(self, handle: dict | None = None) -> object:
        """What the configured activity probe says now, or None when there is
        no probe to ask. A glob yields the newest mtime among its matches (`**`
        is recursive); a command yields True when it exits 0. A relative glob
        is taken under the team directory. A command's `{agent}` and
        `{conversation}` are filled from `handle` exactly as start and deliver
        fill theirs, so a probe can ask about the turn's own conversation; a
        probe run with no turn has no conversation to fill."""
        if self.activity_argv:
            values = {k: handle[k] for k in ("agent", "conversation")
                      if handle and handle.get(k)}
            argv = self._fill(self.activity_argv, **values)
            try:
                r = subprocess.run(argv, capture_output=True, text=True,
                                   timeout=self.start_timeout, env=self._env(""))
                return r.returncode == 0
            except (OSError, subprocess.SubprocessError) as e:
                self._activity_error(str(e))
                return None
        if self.activity_glob:
            pattern = self.activity_glob
            if not Path(pattern).is_absolute():
                pattern = str(self.team_dir / pattern)
            try:
                mtimes = [Path(p).stat().st_mtime
                          for p in glob.glob(pattern, recursive=True)
                          if Path(p).exists()]
                return max(mtimes) if mtimes else None
            except OSError as e:
                self._activity_error(str(e))
                return None
        return None

    def _activity_error(self, message: str) -> None:
        """A probe that cannot run is not activity; say so once, not every
        poll, so a misconfigured probe is visible without flooding the log."""
        if getattr(self, "_activity_failed", False):
            return
        self._activity_failed = True
        try:
            self.observer.record_event("host_activity", error=message[:300])
        except Exception:
            pass

    def _activity_seed(self, handle: dict) -> None:
        """Record the probe's state at the turn's start, so "changed since the
        last look" means since the turn began -- not "the file happened to
        exist" at the first deadline."""
        if self.activity_glob:
            handle["activity_sig"] = self._activity_probe(handle)

    def _activity_extends(self, handle: dict) -> bool:
        """Whether fresh activity buys `handle` another interval before its
        deadline, and the turn is still under `activity_cap` from its start.
        A glob extends when its newest mtime has moved since the turn began; a
        command extends whenever it exits 0, a direct "still busy" each look.
        The cap, not the clock, is what ends a turn whose work never stops."""
        if not (self.activity_glob or self.activity_argv):
            return False
        now = time.time()
        if now >= handle["started"] + self.activity_cap:
            return False
        sig = self._activity_probe(handle)
        if sig is None:
            return False
        fresh = (sig is True) if self.activity_argv else (sig != handle.get("activity_sig"))
        if not fresh:
            return False
        handle["activity_sig"] = sig
        # Never schedule past the cap: the next deadline is the sooner of a
        # fresh interval and the cap itself, so a turn stopped exactly at the
        # cap, not up to a `timeout` beyond it.
        handle["deadline"] = min(now + handle.get("timeout", self.timeout),
                                 handle["started"] + self.activity_cap)
        return True

    # --- the turn ---------------------------------------------------------

    def begin(self, agent: str, message: str) -> dict:
        t0 = time.monotonic()
        handle = {"agent": agent, "started": time.time(), "timeout": self.timeout}
        self._activity_seed(handle)
        try:
            conv = self.conversation_id(agent)
            if conv is None:
                conv = self._start(agent)
                # Register, then deliver: see "Two-phase start".
                self.remember_conversation(agent, conv)
                self.verb("title", {"conversation": conv, "agent": agent,
                                    "title": self.title_format.format(
                                        agent=agent, team=self.team_dir.parent.name)}, agent)
                signal = self.signal_path(conv)
                # The turn's own timeout, not start_timeout: a host that
                # initialises its tool servers synchronously spends that on
                # the first turn, and start_timeout bounds commands, not turns.
                # Its own probe state: the primer turn is bounded on its own
                # clock and cap, not the delivered turn's.
                primer = {"started": time.time(), "timeout": self.timeout,
                          "agent": agent, "conversation": conv}
                self._activity_seed(primer)
                if not self._wait_lines(signal, 0, self.timeout, primer):
                    raise RuntimeError("the primer turn never ended; is the stop "
                                       f"hook writing to {signal}?")
                self._seen[conv] = len(self._lines(signal))
                self._save_seen()
                message = f"{self._brief(agent)}\n\n---\n\n{message}"
            signal = self.signal_path(conv)
            before = len(self._lines(signal))
            self._watermark(conv, before)
            self._note_untracked(agent, conv, before)
            sent = time.monotonic()
            try:
                self._deliver(agent, conv, message)
            except (subprocess.TimeoutExpired, host_http.Unconfirmed):
                # See "A delivery that was never confirmed".
                handle["unconfirmed"] = True
                try:
                    self.observer.record_event("host_deliver_unconfirmed", agent=agent,
                                               conversation=conv,
                                               after_s=round(time.monotonic() - sent, 1))
                except Exception:
                    pass
        except Exception as e:                      # noqa: BLE001 - report, never raise
            handle["error"] = f"[error: {agent} failed: {type(e).__name__}: {e}]"
            handle["raised"] = repr(e)
            return handle
        handle.update(conversation=conv, signal=str(signal), before=before)
        return handle

    def poll(self, handle: dict) -> str | None:
        if handle.get("error"):
            return handle["error"]
        agent, conv = handle["agent"], handle["conversation"]
        lines = self._lines(Path(handle["signal"]))
        if len(lines) > handle["before"] + 1:
            # More turns ended than this one: the operator took turns in the
            # host's own UI. They are on the record as the host's, not ours.
            self._note_untracked(agent, conv, len(lines) - 1, after=handle["before"])
        if len(lines) <= handle["before"]:
            if self.idle_argv and self._idle_reply(handle):
                self._cancel(agent, conv)
                self._late[conv] = self._late.get(conv, 0) + 1
                try:
                    self.observer.record_turn(agent=agent, conversation=conv,
                                              duration_s=time.time() - handle["started"],
                                              model=self.model_for(agent) or None,
                                              ended_by="idle_reply", **self.meta_for(agent))
                except Exception:
                    pass
                return ""
            if time.time() < handle.get("deadline", handle["started"] + handle.get("timeout", self.timeout)):
                return None
            if self._activity_extends(handle):
                return None
            # Cancel on timeout: a turn that outlives its clock kept executing
            # and overwrote another agent's files.
            self._cancel(agent, conv)
            unsure = "; its delivery was never confirmed" if handle.get("unconfirmed") else ""
            err = (f"[error: {agent} timed out after {handle.get('timeout', self.timeout):.0f}s; "
                   f"cancel sent{unsure}]")
            self._record_failure(agent, conv, err, handle)
            return err
        dur = time.time() - handle["started"]
        self._seen[conv] = len(lines)
        self._save_seen()
        last = lines[-1]
        tokens = {}
        try:
            doc = json.loads(last)
            if isinstance(doc, dict):
                if doc.get("error"):
                    err = f"[error: {agent} failed: {doc['error']}]"
                    self._record_failure(agent, conv, err, handle)
                    return err
                tokens = {k: doc.get(k) for k in
                          ("input_tokens", "output_tokens", "cache_read_tokens",
                           "total_tokens", "context_tokens")
                          if doc.get(k) is not None}
                # The model that ran the turn, when the host says: a host
                # that falls back or is overridden runs something other than
                # what the roster asked for, and the record should say so.
                if isinstance(doc.get("model"), str) and doc["model"].strip():
                    tokens["model"] = doc["model"].strip()
        except ValueError:
            pass
        tokens.setdefault("model", self.model_for(agent) or None)
        try:
            self.observer.record_turn(agent=agent, conversation=conv, duration_s=dur,
                                      **tokens, **self.meta_for(agent))
        except Exception:
            pass
        if ("mark_read" in self.verbs or "mark_read" in self.http) and not self._told_operator(agent, handle["started"]):
            # Nothing for the operator: the host's unread mark would only
            # send them to a conversation with nothing in it for them.
            self.verb("mark_read", {"conversation": conv, "agent": agent}, agent)
        return ""           # no transcript on this host; the turn ended

    def _told_operator(self, agent: str, since: float) -> bool:
        """Whether `agent` wrote to the operator (a direct message, or an
        @mention) since `since`, by the bus record."""
        from . import logtail
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since - 1))
        for r in logtail.newest(self.team_dir / "bus.jsonl", contains=f'"from": "{agent}"'.encode()):
            if str(r.get("ts") or "") < cutoff:
                return False
            if r.get("from") == agent and (r.get("to") == "user" or "user" in (r.get("mentions") or [])):
                return True
        return False

    def reset(self, agent: str | None = None) -> None:
        retiring = self.conversations()
        retiring = (retiring if agent is None else
                    {agent: retiring[agent]} if agent in retiring else {})
        super().reset(agent)
        for name, conv in retiring.items():
            self.verb("archive", {"conversation": conv, "agent": name}, name)

    def judge(self, prompt: str, model: str | None = None) -> str:
        """The host's own model, on a prompt with no tools (the "judge" verb)."""
        out = self.verb("judge", {"prompt": prompt, "model": model or ""})
        if out is None:
            raise RuntimeError("no judge verb, or it failed")
        return out

    def _note_untracked(self, agent: str, conv: str, count: int,
                        after: int | None = None) -> None:
        """Record turns that ended without this runner starting them.

        The stop hook fires for every turn, including ones the operator
        starts in the host's UI; before this they left no trace in
        events.jsonl, so an agent could do an afternoon's work the record
        never saw. Each extra signal line becomes a turn event marked
        started_by "host".
        """
        seen = self._watermark(conv, count) if after is None else after
        late = min(self._late.get(conv, 0), max(0, count - seen))
        if late:                    # a turn idle_finish already ended, reported late
            self._late[conv] -= late
            seen += late
        lines = self._lines(self.signal_path(conv)) if count > seen else []
        for i in range(seen, count):
            # What the hook said of the turn, so a turn in the host's own
            # UI still says how full the context is (memory triggers and
            # the memory nudge read it).
            said = {}
            try:
                doc = json.loads(lines[i]) if i < len(lines) else None
                if isinstance(doc, dict):
                    said = {k: doc[k] for k in ("input_tokens", "output_tokens",
                                                "cache_read_tokens", "total_tokens",
                                                "context_tokens", "model")
                            if doc.get(k) is not None}
            except ValueError:
                pass
            try:
                self.observer.record_turn(agent=agent, conversation=conv,
                                          duration_s=None, started_by="host",
                                          signal_line=i + 1, **said)
            except Exception:
                pass
        if count > self._seen.get(conv, 0):
            self._seen[conv] = count
            self._save_seen()

    def _idle_reply(self, handle: dict) -> bool:
        """Whether the turn has sat on a final reply with no tool calls for
        idle_after seconds (see "A reply the stop hook never reports")."""
        now = time.time()
        if now - handle.get("idle_checked", 0) < self.idle_every:
            return False
        handle["idle_checked"] = now
        try:
            out = subprocess.run(self._fill(self.idle_argv, agent=handle["agent"],
                                            conversation=handle["conversation"]),
                                 capture_output=True, text=True, timeout=self.start_timeout,
                                 env=self._env(handle["agent"]))
            step = json.loads(out.stdout.strip() or "null")
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        calls = step.get("tool_calls") if isinstance(step, dict) else None
        final = (isinstance(step, dict) and step.get("kind") == "reply"
                 and not (len(calls) if isinstance(calls, list) else calls))
        if not final:
            handle.pop("idle_since", None)
            return False
        mark = json.dumps(step, sort_keys=True)
        if handle.get("idle_step") != mark:
            handle["idle_step"], handle["idle_since"] = mark, now
            return False
        return now - handle["idle_since"] >= self.idle_after

    def _record_failure(self, agent, conv, err, handle):
        try:
            self.observer.record_failure(agent, conv or "", err,
                                         duration_s=time.time() - handle["started"])
        except Exception:
            pass

    def cancel(self, handle: dict) -> None:
        if handle.get("conversation"):
            self._cancel(handle["agent"], handle["conversation"])

    def wait_turn(self, timeout: float) -> None:
        time.sleep(min(timeout, self.poll_seconds))

    def wake(self, agent: str, message: str) -> str:
        """begin() then poll() until the turn ends -- the blocking form."""
        handle = self.begin(agent, message)
        while True:
            reply = self.poll(handle)
            if reply is not None:
                return reply
            time.sleep(self.poll_seconds)
