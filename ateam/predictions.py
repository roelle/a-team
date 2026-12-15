"""How agents expect the operator to react, and how the operator did.

## Why this file exists

Asked for by a team that kept it by hand (its "core principle 8", a log and
a weekly hit rate): "Every message an agent sends to the operator carries a
one-line predicted reaction. When the operator replies in that thread, the
supervisor records it, a reviewer (not the author) marks hit or miss, and
--report shows each agent's hit rate. It measures whether agents are getting
better at modeling the operator from normal work, not evals, and turns each
miss into a memory lesson." And from the operator: the team should be able
to write like them when it needs to, and several models should get it there.

## The loop

1. An agent writing to the operator -- send_to_teammate to "user", or a
   channel post that mentions them -- passes `predicted`: one line on how
   it expects them to react. It goes on the record with the message and is
   never shown in it. With "require": true it must.
2. The operator's reaction is their first message after it that replies in
   its thread or, for a direct message, their next one to that agent --
   unless the agent wrote to them again there first with a new prediction,
   which then gets it. The supervisor finds these as they happen and writes
   them to predictions.jsonl ("paired").
3. Someone other than the author marks each one hit or miss, with why:
   the "judge" model, if the roster names one (a different model from the
   agent's is the point: one model does not grade its own guess); else the
   "reviewer" agent, sent the pairs to mark; or anyone, with
   mark_prediction.
4. A miss goes back to its author as a review, to be saved as a lesson
   about the operator ("lessons": false turns that off).
5. `python -m ateam.supervisor --report` shows each agent's hit rate.

Roster: "operator_predictions": {"require": false, "judge": null,
"reviewer": null, "lessons": true}. Any of the recall judge's settings
("judge_via", "key_env", ...) may sit beside "judge".

predictions.jsonl rows: {"event": "paired", msg_id, author, predicted,
message, actual_reply_id, actual, ts}; {"event": "marked", msg_id, verdict,
by, why, ts}; {"event": "lesson", msg_id, ts}; and, from the operator model
(ateam.operator_model), {"event": "scored", msg_id, author, score, note} and
{"event": "feedback", msg_id, author, correction, stated_reason, by}.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import filelock

FILE = "predictions.jsonl"
VERDICTS = ("hit", "miss")
DEFAULTS = {"require": False, "judge": None, "reviewer": None, "lessons": True}

JUDGE_PROMPT = """An agent wrote this to the person it works for, and predicted how they would react.

<message>
{message}
</message>

<predicted>
{predicted}
</predicted>

<actual_reply>
{actual}
</actual_reply>

Did the prediction get the reaction right in substance -- whether they agreed, objected, asked for something, or redirected, and what about? Wording does not matter; the point they made does. Return JSON {{"verdict": "hit" or "miss", "why": "one sentence"}}."""


def config(team_dir) -> dict:
    try:
        doc = json.loads((Path(team_dir) / "roster.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    v = doc.get("operator_predictions")
    return {**DEFAULTS, **(v if isinstance(v, dict) else {})}


def _path(team_dir) -> Path:
    return Path(team_dir) / FILE


def rows(team_dir) -> list[dict]:
    try:
        text = _path(team_dir).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _append(team_dir, row: dict) -> None:
    path = _path(team_dir)
    with filelock.locked(path):
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")


def _stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# --- pairing --------------------------------------------------------------------------

def _where(m: dict) -> tuple:
    """The conversation a message is in: a channel thread, or a direct pair."""
    if m.get("channel"):
        return ("#", m["channel"], m.get("thread") or m.get("id"))
    other = m.get("to") if m.get("from") == "user" else m.get("from")
    return ("dm", other)


def reactions(bus: list[dict]) -> list[dict]:
    """[{"message": the predicted message, "reply": the operator's reaction
    or None}] for every message with a prediction, oldest first."""
    out = []
    for i, p in enumerate(bus):
        if not p.get("predicted") or p.get("from") in ("user", "supervisor"):
            continue
        where, root, reply = _where(p), p.get("thread") or p.get("id"), None
        for m in bus[i + 1:]:
            if m.get("from") == p.get("from") and m.get("predicted") and _where(m) == where:
                break                       # asked again: the next one gets the answer
            if m.get("from") != "user":
                continue
            if m.get("thread") == root or (
                    where[0] == "dm" and not m.get("channel") and m.get("to") == p.get("from")):
                reply = m
                break
        out.append({"message": p, "reply": reply})
    return out


def sync(team_dir) -> list[dict]:
    """Write down the reactions found since the last look; return the new
    "paired" rows."""
    from .record import Record
    done = {r.get("msg_id") for r in rows(team_dir) if r.get("event") == "paired"}
    new = []
    for x in reactions(Record(team_dir).bus()):
        p, r = x["message"], x["reply"]
        if r is None or p.get("id") in done:
            continue
        row = {"event": "paired", "msg_id": p.get("id"), "author": p.get("from"),
               "predicted": p.get("predicted"), "message": (p.get("content") or "")[:2000],
               "actual_reply_id": r.get("id"), "actual": (r.get("content") or "")[:2000],
               "ts": _stamp()}
        _append(team_dir, row)
        new.append(row)
    return new


# --- marking ------------------------------------------------------------------------------

class PredictionError(ValueError):
    """Something the caller can fix, as a sentence."""


def state(team_dir) -> dict[str, dict]:
    """{msg_id: the paired row, with its latest "verdict", "by", "why" and
    whether its "lesson" was sent}."""
    out: dict[str, dict] = {}
    for r in rows(team_dir):
        mid = r.get("msg_id")
        if r.get("event") == "paired":
            out[mid] = dict(r)
        elif mid in out and r.get("event") == "marked":
            out[mid].update(verdict=r.get("verdict"), by=r.get("by"), why=r.get("why"))
        elif mid in out and r.get("event") == "lesson":
            out[mid]["lesson"] = True
    return out


def mark(team_dir, msg_id: str, verdict: str, by: str, why: str = "") -> dict:
    verdict = (verdict or "").strip().lower()
    if verdict not in VERDICTS:
        raise PredictionError("verdict is hit or miss")
    pair = state(team_dir).get(msg_id)
    if pair is None:
        waiting = [m for m, p in state(team_dir).items() if not p.get("verdict")]
        raise PredictionError(f"no reaction is recorded for message {msg_id!r}"
                              + (f"; waiting to be marked: {', '.join(waiting[:10])}"
                                 if waiting else ""))
    if by == pair.get("author"):
        raise PredictionError("the author does not mark their own prediction")
    row = {"event": "marked", "msg_id": msg_id, "verdict": verdict, "by": by,
           "why": (why or "").strip(), "ts": _stamp()}
    _append(team_dir, row)
    return row


def judge(team_dir, pair: dict, cfg: dict | None = None) -> dict | None:
    """Mark a pair with the configured judge model. None when there is none
    or it could not answer."""
    cfg = cfg or config(team_dir)
    model = cfg.get("judge")
    if not model:
        return None
    from . import recall
    backend = recall.backend_for({**recall.DEFAULTS, **cfg, "judge": model, "agy_model": model})
    if not backend.available:
        return None
    try:
        ans = backend.ask(JUDGE_PROMPT.format(message=pair.get("message", ""),
                                              predicted=pair.get("predicted", ""),
                                              actual=pair.get("actual", "")))
    except Exception:
        return None
    verdict = str(ans.get("verdict") or "").strip().lower() if isinstance(ans, dict) else ""
    if verdict not in VERDICTS:
        return None
    return mark(team_dir, pair["msg_id"], verdict, f"judge:{model}", str(ans.get("why") or ""))


def record_feedback(team_dir, msg_id: str, correction: str = "", stated_reason: str = "",
                    by: str = "user") -> dict:
    """The operator's correction of an agent's message and the reason they
    give, as a "feedback" row: kept apart from what they write in
    conversation ("paired"), so a model of the operator can tell what they
    said they want from how they happened to put it. Downstream ask #24."""
    from .record import Record
    msg = next((m for m in Record(team_dir).bus() if m.get("id") == msg_id), None)
    if msg is None:
        raise PredictionError(f"no message {msg_id!r}")
    if msg.get("from") in ("user", "supervisor"):
        raise PredictionError("feedback is on an agent's message")
    if not (correction or "").strip() and not (stated_reason or "").strip():
        raise PredictionError("say what was wrong (a reason) or what it should have said")
    row = {"event": "feedback", "msg_id": msg_id, "author": msg.get("from"),
           "correction": (correction or "").strip()[:4000],
           "stated_reason": (stated_reason or "").strip()[:2000], "by": by, "ts": _stamp()}
    _append(team_dir, row)
    return row


def feedback(team_dir) -> list[dict]:
    """Every feedback row, oldest first."""
    return [r for r in rows(team_dir) if r.get("event") == "feedback"]


def lesson_text(pair: dict) -> str:
    return (f"Your prediction of the operator's reaction missed (message {pair.get('msg_id')}).\n"
            f"You wrote: {pair.get('message', '')[:600]}\n"
            f"You predicted: {pair.get('predicted')}\n"
            f"They replied: {pair.get('actual', '')[:600]}\n"
            + (f"Marked by {pair.get('by')}: {pair.get('why')}\n" if pair.get("why") else "")
            + "What does this tell you about how they think, decide or like to be written "
              "to? Save it with save_memory, so your next prediction is closer.")


def lessons_due(team_dir) -> list[dict]:
    """Misses whose lesson has not been sent."""
    return [p for p in state(team_dir).values() if p.get("verdict") == "miss" and not p.get("lesson")]


def lesson_sent(team_dir, msg_id: str) -> None:
    _append(team_dir, {"event": "lesson", "msg_id": msg_id, "ts": _stamp()})


# --- the numbers ------------------------------------------------------------------------------

def report(team_dir, days: float | None = None, now: float | None = None) -> dict[str, dict]:
    """{agent: {"predicted", "answered", "marked", "hits", "misses", "rate"}}:
    messages with a prediction, how many the operator reacted to, how many
    were marked, and the share of those that were hits (None before any)."""
    from .record import Record
    cutoff = "" if days is None else time.strftime(
        "%Y-%m-%d %H:%M:%S", time.localtime((now or time.time()) - days * 86400))
    out: dict[str, dict] = {}

    def row(agent):
        return out.setdefault(agent, {"predicted": 0, "answered": 0, "marked": 0,
                                      "hits": 0, "misses": 0, "rate": None})
    for m in Record(team_dir).bus():
        if m.get("predicted") and m.get("from") not in ("user", "supervisor") \
                and str(m.get("ts") or "") >= cutoff:
            row(m["from"])["predicted"] += 1
    for p in state(team_dir).values():
        if str(p.get("ts") or "") < cutoff:
            continue
        r = row(p.get("author") or "?")
        r["answered"] += 1
        if p.get("verdict") in VERDICTS:
            r["marked"] += 1
            r["hits" if p["verdict"] == "hit" else "misses"] += 1
    for r in out.values():
        r["rate"] = round(r["hits"] / r["marked"], 3) if r["marked"] else None
    return out


def format_report(rep: dict[str, dict]) -> str:
    if not rep:
        return ""
    lines = ["", "Predicted operator reactions (hit rate = hits / marked):"]
    for agent, r in sorted(rep.items()):
        rate = f"{r['rate']:.0%}" if r["rate"] is not None else "--"
        lines.append(f"  {agent:<14} {rate:>5}  {r['hits']} hit, {r['misses']} miss of "
                     f"{r['marked']} marked; {r['answered']} answered of {r['predicted']} predicted")
    return "\n".join(lines)
