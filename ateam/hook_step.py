"""Step hooks for a host that runs a command around tool and model calls.

    python -m ateam.hook_step tool  < call.json     # after a tool call
    python -m ateam.hook_step model < step.json     # before a model call

The installed plugin wires these to agy's PostToolUse and PreInvocation, which
is how an agent on the CLI gets mail and repeat notes mid-turn (ateam.steer).
`tool` counts the call, puts it on the record where the team's runner does
not (a `tool_call` event, which is what triggers are learned from and what
Activity shows), and prints {}. `model` prints whatever is due as a message
in the conversation, or {} when nothing is:

    {"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}

A system message, because agy keeps it in the conversation; an ephemeral one
would be gone if the model's next step was spent on something else. Another
host's shape is a preset's "step_envelope" (ateam.host_preset).

`tool` reads the call as ateam.hook_pre_tool_use does, and how it went from
whichever of these the host sends:

    result: "tool_response" | "tool_result" | "tool_output" | "result" |
            "response" | "output" (or camelCase): text, or an object, whose
            "error", "isError" or non-zero "exitCode" make it a failure
    error:  "error" | "tool_error" | "error_message" (or camelCase)
    time:   "duration_ms" | "durationMs" | "duration_s"

A host whose payload carries neither is recorded with the call alone, which
still says what the agent did and in what order. A host that reports a
tool's failure only as text: the roster's "error_patterns" (regular
expressions, team-wide and per agent) turn a matching result into an error.

The hooks run in a person's own agy sessions too, wherever the plugin is
installed, so anything not a team agent leaves at once. Exits 0 whatever
happens: a hook that fails must not fail the turn it is watching.

## Turns the operator starts in the host

A wake carries the roster's `operator_reminder` and its `memory_nudge_tokens`
nudge (supervisor._wake_notes). A turn the operator starts by typing into
the agent's own pane is no wake, and a team kept a hook of its own to say
the same there. Now `model`, for a team agent with no supervised turn in
flight, adds:

- the roster's `direct_reminder` -- top level, or in the agent's entry,
  which wins -- once at the start of each such turn: the first model call
  after `direct_reminder_gap` seconds (default 60) with no step, model or
  tool, by that agent;
- the memory nudge, once each time the agent's context passes
  `memory_nudge_tokens` (again only after it has fallen back below).
"""
import json
import os
import sys


def run(event: str, payload: dict) -> dict:
    from . import hook_pre_tool_use, scope, steer
    team_dir = scope.team_dir(os.environ.get("ATEAM_TEAM_DIR"))
    agent, tool, args = hook_pre_tool_use.parse(payload, team_dir)
    if not agent:
        return {}
    if event == "tool":
        if tool:
            record(team_dir, agent, tool, args, payload)
            steer.count_call(team_dir, agent, tool, args)
        direct(team_dir, agent, step_only=True)
        return {}
    note = "\n\n".join(x for x in (steer.take_notes(team_dir, agent),
                                    direct(team_dir, agent)) if x)
    if not note:
        return {}
    from . import host_preset
    return host_preset.envelope(host_preset.load(), note)


DIRECT = "direct_turns.json"
NUDGE = ("[Your conversation holds {size:,} tokens. Before it is compacted, save what "
         "you have learned that a later you would need -- decisions, pitfalls, where "
         "things are -- with save_memory. This reminder comes once each time your "
         "context passes {limit:,}.]")


def direct(team_dir, agent: str, step_only: bool = False, now: float | None = None) -> str:
    """What a turn the operator started in the host should carry (see "Turns
    the operator starts in the host"), "" when nothing; with `step_only`,
    only note that the agent took a step. Never raises."""
    try:
        import time
        from pathlib import Path

        from . import filelock, roster as roster_lib, steer, triggers
        if steer.turn_of(team_dir, agent):
            return ""                       # a wake: the supervisor said it already
        now = time.time() if now is None else now
        doc = roster_lib.load(Path(team_dir) / "roster.json")
        entry = next((a for a in doc.get("agents", []) if a.get("name") == agent), {})

        def setting(key, default=None):
            return entry[key] if key in entry else doc.get(key, default)
        path = Path(team_dir) / DIRECT
        out = []
        with filelock.locked(path):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
                state = state if isinstance(state, dict) else {}
            except (OSError, ValueError):
                state = {}
            mine = state.setdefault(agent, {})
            gap = setting("direct_reminder_gap", 60)
            gap = gap if isinstance(gap, (int, float)) and not isinstance(gap, bool) else 60
            new_turn = now - float(mine.get("last") or 0) >= gap
            mine["last"] = now
            if not step_only:
                reminder = setting("direct_reminder")
                if new_turn and isinstance(reminder, str) and reminder.strip():
                    out.append(f"[Reminder from the operator] {reminder.strip()}")
                limit = setting("memory_nudge_tokens")
                if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
                    size = triggers.context_tokens(team_dir, agent)
                    if size is not None and size <= limit:
                        mine.pop("nudged", None)        # below again: the next crossing counts
                    elif size and not mine.get("nudged"):
                        mine["nudged"] = True
                        out.append(NUDGE.format(size=size, limit=limit))
            tmp = path.with_name(f".{path.name}.{os.getpid()}")
            tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
            os.replace(tmp, path)
        return "\n\n".join(out)
    except Exception as e:
        print(f"[hook_step: direct-turn notes skipped: {type(e).__name__}: {e}]", file=sys.stderr)
        return ""


RESULT_KEYS = ("tool_response", "toolResponse", "tool_result", "toolResult", "tool_output",
               "toolOutput", "result", "response", "output")
ERROR_KEYS = ("error", "tool_error", "toolError", "error_message", "errorMessage")
EXIT_KEYS = ("exitCode", "exit_code", "ExitCode", "returncode")


def _say(v) -> str:
    """What a host sent as a result or an error, as text: a string, an MCP
    result's text parts, an error object's message, or the JSON of it."""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        parts = v.get("content")
        if isinstance(parts, list):
            text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
            if text:
                return text
        for k in ("message", "stderr", "text", "output", "stdout"):
            if isinstance(v.get(k), str) and v[k]:
                return v[k]
    return json.dumps(v, default=str)


def outcome(payload: dict) -> tuple[str | None, str | None]:
    """(result, error) of the call this payload reports; one of them None,
    both when the host says nothing of how it went."""
    call = payload.get("toolCall") or payload.get("tool_call")
    if isinstance(call, dict):
        payload = {**call, **payload}
    error = next((payload[k] for k in ERROR_KEYS if payload.get(k)), None)
    if error is not None:
        return None, _say(error)
    res = next((payload[k] for k in RESULT_KEYS if payload.get(k) is not None), None)
    if res is None:
        return None, None
    if isinstance(res, dict):
        inner = next((res[k] for k in ERROR_KEYS if res.get(k)), None)
        if inner is not None:
            return None, _say(inner)
        code = next((res[k] for k in EXIT_KEYS if isinstance(res.get(k), int)
                     and not isinstance(res.get(k), bool)), 0)
        if code:
            return None, f"exit {code}: {_say(res)}"
        if res.get("isError") or res.get("is_error"):
            return None, _say(res)
    return _say(res), None


def _looks_failed(team_dir, agent: str, text: str) -> bool:
    """A host that reports a tool's failure only as text: the roster's
    "error_patterns" (regular expressions, team-wide and per agent) say
    which results are errors. Downstream ask #19."""
    import re
    try:
        from . import policy
        roster = policy.load_roster(team_dir)
        entry = next((a for a in roster.get("agents", []) if a.get("name") == agent), {})
        pats = list(roster.get("error_patterns") or []) + list(entry.get("error_patterns") or [])
        return any(re.search(p, text, re.M) for p in pats if isinstance(p, str) and p)
    except (Exception, re.error):
        return False


def record(team_dir, agent: str, tool: str, args: dict, payload: dict) -> None:
    """Put the call on the record, in a supervised turn whose runner does
    not record its calls itself. Never raises."""
    try:
        from . import observer, steer
        turn = steer.turn_of(team_dir, agent)
        if not turn or turn.get("calls"):
            return
        result, error = outcome(payload)
        if result and error is None and _looks_failed(team_dir, agent, result):
            result, error = None, result
        ms = next((payload[k] for k in ("duration_ms", "durationMs")
                   if isinstance(payload.get(k), (int, float))), None)
        secs = ms / 1000 if ms is not None else payload.get("duration_s")
        conv = next((str(payload[k]) for k in ("conversation_id", "conversationId", "session_id",
                                               "sessionId", "conversation") if payload.get(k)), "")
        obs = observer.load(config={"team_dir": str(team_dir)}) \
            if not os.environ.get("ATEAM_OBSERVER_CONFIG") else observer.load()
        obs.record_tool_call(agent=agent, conversation=conv, tool=tool, args=args,
                             result=result, error=error,
                             duration_s=secs if isinstance(secs, (int, float)) else None)
    except (Exception, SystemExit) as e:    # an observer that will not load exits
        print(f"[hook_step: call not recorded: {type(e).__name__}: {e}]", file=sys.stderr)


def main() -> int:
    out = {}
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if isinstance(payload, dict) and sys.argv[1:] and sys.argv[1] in ("tool", "model"):
            out = run(sys.argv[1], payload)
    except Exception as e:
        print(f"[hook_step: {type(e).__name__}: {e}]", file=sys.stderr)
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
