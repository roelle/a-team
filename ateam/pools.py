"""Model pools: models that share one quota, how much of it is left, how
often it runs out, and what runs on it when there is little.

Asked for by a team whose best models share a daily quota: "We want useful
work to exhaust a preferred model daily pool often (~50% of days or more).
Can we see shared quota remaining and how often each pool runs out, keep
priority work moving through automatic switches, and return to preferred
models when the quota resets?" And: "it needs to be configurable with pools.
It changes too often. New models come in. M models. N pools."

A cool-down (Runner.cool_down) is about one model: refused, it is passed over
for ten minutes. A quota is shared. When one model of a pool is refused for
it, the next in the same pool will be too, and ten minutes later so will the
first. So the roster can say which models share what:

    "model_pools": {
      "preferred": {"models": ["gpt-6-astra*"], "window": "20h", "reserve": 0.25},
      "neon":      {"models": ["gemini-4-neon*"]}
    },
    "fallback_models": ["gemini-4-neon", "gemini-3.8-flash"],
    "pool_priority": {"user": true, "tasks": ["P0", "P1"], "agents": ["manager"]}

`models` are names with * and ?, so a new release of a family joins its pool
by itself; a model may be in several pools, and one in none works as before.
The roster is read at each turn: nothing needs a restart. Optional, per pool:

    window        how long the quota's window is ("20h", "7d"): the longest a
                  pool that gave no reset time is passed over
    reserve       0-1: with this much left or less, only priority work runs
                  on the pool; the rest runs on its fallbacks
    limits        the limits that are this pool's, by the names a reading
                  gives them, where the models a reading names do not tell
    out_patterns  regular expressions: what this runtime says when it is out

## Knowing what is left

Readings are ateam.quota's: what the Claude and Codex runners see in their
turns, and, for a runtime that has to be asked, `poll()`, which the
supervisor runs every few minutes while the team works. The agy CLI is asked
with `agy usage --json`, a host with its `quota` verb, and anything else with
a command the roster names: "quota": {"command": [argv], "every": 300}. See
ateam.quota.parse for what it may print.

## Running out, and coming back

A pool is out when a reading says nothing is left, or a turn is refused in
words that mean a quota (says_out), not a passing rate limit. Every agent on
it then runs on the first of its fallbacks in a pool that is not out. It is
back at the reset time the reading or the refusal gave. With neither -- a
rolling window gives its quota back bit by bit and may name no time -- one
turn tries it again after 10 minutes, then 20, 40, and at most an hour,
until one gets through. A reading that shows quota ends it at once.

## Priority work

A turn is priority when the operator's own message is in it ("user"), when it
is about a task of a listed priority, or is by an agent that owns one now
("tasks"), or when the agent is listed ("agents"). Those are the defaults
above, less the agent. It matters only with a `reserve` and a reading to hold
it against.

## The record

<team_dir>/pools.jsonl has a row each time a pool runs out, comes back, or
its window resets with quota unused; `status()` counts them: on how many days
it ran out, for how long, and how much was left over at the resets. The last
two are there because running out is easy: the point is to run out on work.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from . import quota

STATE = "pools.json"
LOG = "pools.jsonl"
PROBE_S = 600.0             # with no reset time: try again after this, doubling
PROBE_MAX_S = 3600.0
#: A refusal that names a wait shorter than this is a rate limit, not an
#: empty pool.
BRIEF_S = 600.0
#: A reading with no reset time of its own is believed for this long.
STALE_S = 3600.0
#: ... and a refusal is taken for a passing one if a reading this recent
#: showed more than ROOM left.
FRESH_S = 600.0
ROOM = 0.05
LONGEST_S = 8 * 86400.0
PRIORITY = {"user": True, "tasks": ["P0", "P1"], "agents": []}

OUT = re.compile(
    r"(?<!rate )\b(?:quota|limit)\b\W+(?:\w+ ){0,3}?(?:reached|exceeded|exhausted|used up)"
    r"|(?:exceeded|reached|hit|exhausted|used up) (?:your|the|its) (?:[\w-]+ ){0,4}?(?<!rate )(?:quota|limit)\b"
    r"|out of (?:quota|usage)|insufficient_quota|usage_?limit_?(?:exceeded|reached)", re.I)


# RESOURCE_EXHAUSTED alone is not in it: Google says it of a busy minute too.


class PoolError(ValueError):
    pass


def seconds(text) -> float | None:
    """"20h", "7d", "90m", "1d 4h", or a number of seconds."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text) if text > 0 else None
    unit = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])[a-z]*", str(text or "").lower())
    return sum(float(n) * unit[u] for n, u in parts) or None


def check(raw) -> dict[str, dict]:
    """The roster's `model_pools`, normalised. PoolError says what is wrong."""
    if raw in (None, "", {}, []):
        return {}
    if not isinstance(raw, dict):
        raise PoolError("model_pools is an object: {\"name\": {\"models\": [...]}}")
    out = {}
    for name, p in raw.items():
        p = {"models": p} if isinstance(p, (list, str)) else p
        if not str(name).strip() or not isinstance(p, dict):
            raise PoolError(f"pool {name!r} is an object with a \"models\" list")
        models = [p.get("models")] if isinstance(p.get("models"), str) else p.get("models")
        models = [str(m).strip() for m in models or [] if str(m).strip()] if isinstance(models, (list, type(None))) else None
        if not models:
            raise PoolError(f"pool {name!r} names no models")
        window = seconds(p.get("window"))
        if p.get("window") and window is None:
            raise PoolError(f"pool {name!r}: window is a length of time such as \"20h\", not {p['window']!r}")
        reserve = p.get("reserve")
        if reserve in (None, ""):
            reserve = 0.0
        if isinstance(reserve, bool) or not isinstance(reserve, (int, float)) or not 0 <= reserve < 1:
            raise PoolError(f"pool {name!r}: reserve is a fraction from 0 up to 1, not {p.get('reserve')!r}")
        patterns = [str(x) for x in p.get("out_patterns") or []]
        for x in patterns:
            try:
                re.compile(x)
            except re.error as e:
                raise PoolError(f"pool {name!r}: out_patterns {x!r}: {e}") from None
        out[str(name).strip()] = {"models": models, "window": window, "reserve": float(reserve),
                                  "limits": [str(x) for x in p.get("limits") or []], "out_patterns": patterns}
    return out


def _roster(team_dir) -> dict:
    try:
        doc = json.loads((Path(team_dir) / "roster.json").read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def config(team_dir) -> dict[str, dict]:
    """The team's pools, {} for none. A pool that is written wrong is left
    out rather than stopping turns; `python -m ateam.models pools` says so."""
    raw, out = _roster(team_dir).get("model_pools"), {}
    for name, p in raw.items() if isinstance(raw, dict) else []:
        try:
            out.update(check({name: p}))
        except PoolError:
            continue
    return out


def of(pools: dict[str, dict], model: str | None) -> list[str]:
    """The pools `model` draws on."""
    return [n for n, p in pools.items()
            if model and any(fnmatch.fnmatchcase(model.lower(), m.lower()) for m in p["models"])]


# --- what is known now ---------------------------------------------------------------

def _load(team_dir) -> dict:
    try:
        doc = json.loads((Path(team_dir) / STATE).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(team_dir, doc: dict) -> None:
    path = Path(team_dir) / STATE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _log(team_dir, now: float, pool: str, event: str, **fields) -> dict:
    row = {"t": round(now), "ts": quota.iso(now), "pool": pool, "event": event,
           **{k: v for k, v in fields.items() if v is not None}}
    with (Path(team_dir) / LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


def _limits(team_dir, name: str, pool: dict) -> list[dict]:
    """The readings that are this pool's, live or not."""
    rows = []
    for r in quota.limits(team_dir):
        if pool["limits"]:
            mine = r["window"] in pool["limits"] or f"{r['account']}/{r['window']}" in pool["limits"]
        else:
            mine = any(of({name: pool}, m) and quota.applies(r, m) for m in r["seen"] + (r["models"] or []))
        if mine:
            rows.append(r)
    return rows


def _tightest(rows: list[dict], now: float) -> dict | None:
    live = [r for r in rows if r["remaining"] is not None
            and (r["resets"] > now if r["resets"] else now - (r["read"] or 0) < STALE_S)]
    return min(live, key=lambda r: r["remaining"], default=None)


def reading(team_dir, name: str, pool: dict, now: float | None = None) -> dict | None:
    """The tightest live limit on a pool: {"remaining", "resets", "read",
    "window", "account", ...}, times in epoch seconds. None if none is known."""
    return _tightest(_limits(team_dir, name, pool), time.time() if now is None else now)


def blocked(team_dir, model: str | None, priority: bool = True, now: float | None = None) -> float | None:
    """Until when `model` is passed over for its pools' sake, or None: one of
    them is out, or down to its reserve and this turn is not priority."""
    pools = config(team_dir)
    names = of(pools, model)
    if not names:
        return None
    now = time.time() if now is None else now
    state, until = _load(team_dir), []
    for n in names:
        st = state.get(n) or {}
        if st.get("out") and (st.get("until") or 0) > now:
            until.append(st["until"])
            continue
        r = reading(team_dir, n, pools[n], now)
        if r is None or (st.get("refused") or 0) > (r["read"] or 0):
            continue
        floor = 0.0 if priority else pools[n]["reserve"]
        if r["remaining"] <= floor:
            until.append(r["resets"] or now + PROBE_S)
    return max(until) if until else None


# --- running out and coming back -------------------------------------------------------

def says_out(text: str, patterns=()) -> bool:
    """Does this failure mean a quota is used up, not a passing rate limit?"""
    return bool(OUT.search(text or "")) or any(re.search(p, text or "", re.I) for p in patterns)


def says_out_for(team_dir, model: str | None, text: str) -> bool:
    """`says_out`, of a model in a pool, by that pool's own words too."""
    pools = config(team_dir)
    names = of(pools, model)
    return bool(names) and says_out(text, [x for n in names for x in pools[n]["out_patterns"]])


_LENGTH = r"((?:\d+(?:\.\d+)?\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])[\s,]*(?:and\s+)?)+)"
_IN = re.compile(r"(?:reset|try again|retry|available|wait)[^\n]{0,40}?\b(?:in|after|for)?\W*" + _LENGTH, re.I)
_DELAY = re.compile(r"retry[-_ ]?(?:delay|after)\W+(\d+(?:\.\d+)?)\s*s?\b", re.I)
_AT = re.compile(r"(?:reset|available|retry)[^\n]{0,40}?(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?)", re.I)
_EPOCH = re.compile(r"reset[a-z_ ]*\W{1,6}(\d{10})(?:\d{3})?\b", re.I)


def reset_in(text: str, now: float | None = None) -> float | None:
    """When a refusal says its limit resets, in epoch seconds, if it does."""
    now = time.time() if now is None else now
    text = text or ""
    at = None
    if m := _AT.search(text):
        try:
            at = datetime.fromisoformat(m[1].replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    if at is None and (m := _EPOCH.search(text)):
        at = float(m[1])
    if at is None and (m := _IN.search(text)):
        at = now + (seconds(m[1]) or 0)
    if at is None and (m := _DELAY.search(text)):
        at = now + float(m[1])
    return at if at is not None and now < at <= now + LONGEST_S else None


def refused(team_dir, model: str | None, error: str, now: float | None = None) -> float | None:
    """A turn on `model` was refused with `error`. If that means its pool is
    out, mark it, and return until when; else None."""
    pools = config(team_dir)
    names = of(pools, model)
    now = time.time() if now is None else now
    if not names or not says_out_for(team_dir, model, error):
        return None
    resets = reset_in(error, now)
    if resets and resets - now < BRIEF_S:
        return None
    from . import filelock
    ends = []
    with filelock.locked(Path(team_dir) / STATE):
        doc = _load(team_dir)
        for n in names:
            r = reading(team_dir, n, pools[n], now)
            if r and r["remaining"] > ROOM and now - (r["read"] or 0) < FRESH_S and len(names) > 1:
                continue                    # it is another of the model's pools
            st = doc.setdefault(n, {})
            if st.get("out") and (st.get("until") or 0) > now:
                ends.append(st["until"])    # known already: several agents were on it
                continue
            began = st.get("out") or now
            tries = int(st.get("tries") or 0) + 1 if st.get("out") else 1
            until = resets or (r["resets"] if r and r["remaining"] <= ROOM else None)
            if until is None:
                until = now + min(PROBE_S * 2 ** (tries - 1), PROBE_MAX_S)
                end = began + (pools[n]["window"] or LONGEST_S)
                until = min(until, end) if end > now else until
            if not st.get("out"):
                _log(team_dir, now, n, "out", how="refused", model=model, until=quota.iso(until),
                     error=(error or "")[:200])
            # Refused while a reading showed plenty: that reading is not of
            # the limit that refused, so it does not say when this is over.
            st["blind"] = bool(r and r["remaining"] > ROOM and now - (r["read"] or 0) < FRESH_S)
            st.update(out=round(began), until=round(until), tries=tries, refused=round(now), known=bool(
                resets or (r and r["resets"] and r["remaining"] <= ROOM)))
            ends.append(until)
        _save(team_dir, doc)
    return max(ends) if ends else None


def _back(team_dir, now: float, name: str, st: dict, how: str) -> dict:
    row = _log(team_dir, now, name, "back", how=how, out_s=round(now - st["out"]))
    for k in ("out", "until", "tries", "known", "blind"):
        st.pop(k, None)
    return row


def ran(team_dir, model: str | None, started: float | None = None, now: float | None = None) -> None:
    """A turn on `model`, begun at `started`, ended well: a pool being tried
    again after a refusal is back."""
    pools = config(team_dir)
    names = of(pools, model)
    if not names or not any((_load(team_dir).get(n) or {}).get("out") for n in names):
        return
    now = time.time() if now is None else now
    from . import filelock
    with filelock.locked(Path(team_dir) / STATE):
        doc = _load(team_dir)
        for n in names:
            st = doc.get(n) or {}
            if st.get("out") and (st.get("until") or 0) <= (started or now):
                _back(team_dir, now, n, st, "a turn ran")
        _save(team_dir, doc)


def tick(team_dir, now: float | None = None) -> list[dict]:
    """Bring each pool up to date with the readings, and write down what
    changed. Returns the rows written, for the supervisor's log."""
    pools = config(team_dir)
    if not pools:
        return []
    now = time.time() if now is None else now
    from . import filelock
    rows = []
    with filelock.locked(Path(team_dir) / STATE):
        doc = _load(team_dir)
        before = json.dumps(doc, sort_keys=True)
        for n, p in pools.items():
            st = doc.get(n)
            if st is None:
                st = doc[n] = {}
                _log(team_dir, now, n, "watching")
            limits = _limits(team_dir, n, p)
            r = _tightest(limits, now)
            newer = r and (r["read"] or 0) > (st.get("refused") or 0)
            if st.get("out"):
                if newer and r["remaining"] > ROOM and not st.get("blind"):
                    rows.append(_back(team_dir, now, n, st, "a reading"))
                elif newer and r["remaining"] <= 0:
                    st["until"], st["known"] = round(r["resets"] or now + PROBE_S), bool(r["resets"])
                elif st.get("known") and st["until"] <= now:
                    rows.append(_back(team_dir, now, n, st, "its reset"))
            elif newer and r["remaining"] <= 0:
                st.update(out=round(now), until=round(r["resets"] or now + PROBE_S), known=bool(r["resets"]))
                rows.append(_log(team_dir, now, n, "out", how="reading", limit=r["window"],
                                 until=quota.iso(st["until"])))
            # A window that ended with quota in it. An unused window's reset
            # moves with the clock on some runtimes, so only one whose time
            # has passed counts.
            seen = st.setdefault("limits", {})
            for x in limits:
                key = f"{x['account']}/{x['window']}"
                old = seen.get(key)
                if old and old["resets"] <= now and not old.get("told"):
                    old["told"] = True
                    rows.append(_log(team_dir, now, n, "reset", limit=x["window"], unused=old["remaining"]))
                if x["resets"] and x["resets"] > now and x["remaining"] is not None:
                    seen[key] = {"remaining": x["remaining"], "resets": round(x["resets"])}
        if json.dumps(doc, sort_keys=True) != before:
            _save(team_dir, doc)
    return rows


# --- priority work ---------------------------------------------------------------------

def priority_config(team_dir) -> dict:
    raw = _roster(team_dir).get("pool_priority")
    cfg = {**PRIORITY, **(raw if isinstance(raw, dict) else {})}
    level = lambda x: re.sub(r"^P?", "P", str(x).strip().upper())     # noqa: E731
    return {"user": bool(cfg["user"]), "agents": [str(a) for a in cfg["agents"] or []],
            "tasks": [level(t) for t in cfg["tasks"] or []]}


def is_priority(team_dir, agent: str, trigger: dict | None) -> bool:
    """Is this turn priority work? A turn with no trigger -- a distill, a
    review of memories -- goes on in the conversation it is about, on its
    model, so it is not turned away."""
    if trigger is None:
        return True
    cfg = priority_config(team_dir)
    if agent in cfg["agents"] or (cfg["user"] and "user" in (trigger.get("senders") or [])):
        return True
    if not cfg["tasks"]:
        return False
    from . import tasks
    try:
        state = tasks.snapshot(team_dir)
    except Exception:
        return True                         # cannot tell: do not hold work back
    named = set(trigger.get("task_ids") or [])
    return any(f"P{t.get('priority')}" in cfg["tasks"] for i, t in state.items()
               if i in named or (t.get("owner") == agent and t.get("status") in ("claimed", "running")))


# --- the report ------------------------------------------------------------------------

def history(team_dir) -> list[dict]:
    try:
        lines = (Path(team_dir) / LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("t"), (int, float)):
            out.append(r)
    return out


def _stats(rows: list[dict], now: float, days: int) -> dict | None:
    if not rows:
        return None
    day = lambda t: datetime.fromtimestamp(t).date()                  # noqa: E731
    first = max(day(rows[0]["t"]), day(now - (days - 1) * 86400))
    since = datetime.combine(first, datetime.min.time()).timestamp()
    outs, spent, began = [], 0.0, None
    for r in rows:
        if r["event"] == "out":
            began = r["t"]
            if r["t"] >= since:
                outs.append(r["t"])
        elif r["event"] == "back" and began is not None:
            spent += max(0.0, r["t"] - max(began, since))
            began = None
    if began is not None:
        spent += now - max(began, since)
    unused = [r["unused"] for r in rows if r["event"] == "reset" and r["t"] >= since and r.get("unused") is not None]
    return {"days": (day(now) - first).days + 1, "days_out": len({day(t) for t in outs}), "times_out": len(outs),
            "out_s": round(spent), "resets": len(unused),
            "unused": round(sum(unused) / len(unused), 3) if unused else None}


def status(team_dir, days: int = 14, now: float | None = None) -> dict:
    """{"pools": [...], "unpooled": [...], "fallback_models", "priority",
    "error"}: each pool's config, what is left of it, whether it is out and
    until when, and over the last `days` how often it ran out. "unpooled" is
    the models the runner offers that no pool names."""
    from . import runner as runner_lib
    now = time.time() if now is None else now
    doc = _roster(team_dir)
    raw, pools, state, rows = doc.get("model_pools"), config(team_dir), _load(team_dir), history(team_dir)
    error = None
    try:
        check(raw)
    except PoolError as e:
        error = str(e)
    try:
        offered = [m["id"] for m in runner_lib.list_models(team_dir=team_dir) or []]
    except Exception:
        offered = []
    out = []
    for n, p in pools.items():
        st, r = state.get(n) or {}, reading(team_dir, n, p, now)
        if r and (st.get("refused") or 0) > (r["read"] or 0):
            r = None                        # a turn has been refused since
        away = bool(st.get("out"))
        out.append({"name": n, "models": p["models"], "reserve": p["reserve"], "limits": p["limits"],
                    "window": (raw.get(n) or {}).get("window") if isinstance(raw.get(n), dict) else None,
                    "offered": [m for m in offered if of({n: p}, m)],
                    "remaining": 0.0 if away else r["remaining"] if r else None,
                    "limit": r["window"] if r else None, "resets_at": quota.iso(r["resets"]) if r else None,
                    "read_at": quota.iso(r["read"]) if r else None, "out": away,
                    "out_since": quota.iso(st["out"]) if away else None,
                    "until": quota.iso(st["until"]) if away else None,
                    "reset_known": bool(st.get("known")) if away else None,
                    "stats": _stats([x for x in rows if x.get("pool") == n], now, days)})
    fb = doc.get("fallback_models")
    return {"pools": out, "unpooled": [m for m in offered if not of(pools, m)] if pools else [], "days": days,
            "fallback_models": fb if isinstance(fb, list) else [fb] if fb else [],
            "priority": priority_config(team_dir), "error": error}


def lines(st: dict) -> list[str]:
    """`status()` for a terminal."""
    out = [f"** {st['error']} **"] if st["error"] else []
    if not st["pools"]:
        return out + ["no pools: name them in the roster's \"model_pools\", or on the app's Admin page"]
    for p in st["pools"]:
        if p["out"]:
            left = f"out since {p['out_since']}, " + (f"back at {p['until']}" if p["reset_known"]
                                                      else f"tried again after {p['until']}")
        elif p["remaining"] is None:
            left = "how much is left is not known"
        else:
            left = f"{round(p['remaining'] * 100)}% left" + (f", resets {p['resets_at']}" if p["resets_at"] else "")
        out.append(f"{p['name']}: {left}")
        out.append(f"    models  {', '.join(p['models'])}" + (f"  ({len(p['offered'])} offered)" if p["offered"] else ""))
        s = p["stats"]
        if s:
            out.append(f"    ran out on {s['days_out']} of {s['days']} days, for {s['out_s'] / 3600:.1f} h in all"
                       + (f"; {round(s['unused'] * 100)}% left unused at {s['resets']} resets" if s["resets"] else ""))
        if p["reserve"]:
            out.append(f"    the last {round(p['reserve'] * 100)}% is for priority work")
    if st["fallback_models"]:
        out.append(f"fallbacks, in order: {', '.join(st['fallback_models'])}")
    if st["unpooled"]:
        out.append(f"offered but in no pool: {', '.join(st['unpooled'])}")
    return out
