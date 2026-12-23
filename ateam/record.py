"""Read the team's record, and follow it as it grows.

The team directory is the record: bus.jsonl (every message), tasks.jsonl,
reviews.jsonl, events.jsonl, channels.json, roster.json, inflight.json and
the supervisor's heartbeat. This is the one place that knows how to read
them, for any client -- a chat UI, a dashboard, a script -- so none of them
parses the files itself and none of them drifts when a format changes.

    rec = Record(team_dir)
    rec.messages(channel="billing")         # a channel's posts, oldest first
    rec.messages(dm=("user", "coder"))       # a direct conversation
    rec.thread("a1b2c3d4e5f6")               # a message and its replies
    rec.presence()                           # who is running, idle, failing
    feed = Feed(team_dir); feed.poll()       # what was appended since last poll

Everything here reads. Changing the team goes through ateam.actions.
"""
import bisect
import functools
import hashlib
import json
import os
import time
from pathlib import Path

from . import channels as channels_lib
from . import duties as duties_lib
from . import logtail

#: Supervisor plumbing: messages a person does not need in the stream.
PLUMBING_SENDERS = {"supervisor"}

#: Messages a person took off Waiting on you without replying, one per line.
CLEARED = "cleared.jsonl"


def _jsonl(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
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


# The logs are parsed once per process: later reads parse only what was
# appended since (ateam.logtail). The app re-read the whole bus on every
# request (six times for one state), so a team's history made every click
# slower; at 20 MB and 11,000 messages a channel took a quarter of a second.
_tail = logtail.tail

#: Most of an event log by weight, and nothing here but an agent's Activity
#: reads them: left out of what is kept in memory, and read from the end of
#: the file when asked for.
TOOL_CALL = "tool_call"
_TOOL_CALL_LINE = logtail._marker(TOOL_CALL)


_BUS: dict[str, tuple] = {}


def _key(m: dict) -> str:
    """A key for a message with no id (written before messages had them), so
    it can be cleared: the same message always makes the same key."""
    raw = json.dumps([m.get(k) for k in ("ts", "from", "to", "channel", "thread", "content")])
    return "msg-" + hashlib.sha1(raw.encode()).hexdigest()[:16]


def _epoch(ts) -> float | None:
    """A record timestamp ("%Y-%m-%d %H:%M:%S", local time) as epoch seconds."""
    return _local(str(ts)[:19], time.tzname)


# The same few thousand timestamps are asked for on every refresh, and
# strptime is slow enough to show: 50,000 turns took half a second.
@functools.lru_cache(maxsize=1 << 17)
def _local(s: str, zone=None) -> float | None:
    # `zone` only keys the memo: local time read after tzset() is another answer.
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


@functools.lru_cache(maxsize=1 << 15)
def _utc(s: str) -> float | None:
    import calendar
    try:
        return float(calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%S")))
    except (ValueError, OverflowError):
        return None


def _lines(path: Path) -> list[str]:
    try:
        return [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        return []


def _json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def is_team(team_dir) -> bool:
    """Whether a directory holds a team (a roster), for finding teams on disk."""
    return (Path(team_dir) / "roster.json").exists()


def instant(ts) -> float | None:
    """Seconds since the epoch for a record's timestamp, whichever kind it
    is. Two are written: UTC ISO ("2026-10-27T19:01:18Z": tasks, model
    overrides, the heartbeat) and local time with a space ("2026-10-27
    12:01:18": the bus, events, reviews, the memory log). Compared as text
    they disagree by the UTC offset, so compare these instead."""
    s = str(ts or "").strip()[:19]
    return _utc(s) if "T" in s else _local(s, time.tzname)


class Record:
    def __init__(self, team_dir):
        self.team_dir = Path(team_dir)

    # --- who -------------------------------------------------------------------

    def roster(self) -> dict:
        return _json(self.team_dir / "roster.json", {"agents": []})

    def agents(self) -> list[str]:
        return [a["name"] for a in self.roster().get("agents", []) if a.get("name")]

    def channels(self) -> dict[str, dict]:
        """Every channel, archived and deleted ones included and flagged as
        such ("archived", "deleted"); a client decides what to show."""
        return channels_lib.load(self.team_dir)

    def operator(self) -> dict:
        """{"name", "handles"}: the human this team works for, if named."""
        from . import roster as roster_lib
        return roster_lib.operator(self.roster())

    def operator_leading_only(self) -> bool:
        """Whether only a handle a post opens with mentions the operator
        (the roster's "operator_mention_position": "leading_only")."""
        from . import channels
        return channels.operator_leading_only(self.roster())

    # --- what was said -----------------------------------------------------------

    def bus(self) -> list[dict]:
        """Every message, with each reply's `thread` set to the first message
        of its thread. Replies used to be stored under whatever message they
        answered, often another reply, where no client looked for them."""
        return list(self._bus()[0])

    def bus_signature(self) -> tuple:
        """Changes whenever bus() would: for caching what is derived from it."""
        return self._bus()[1]

    def _bus(self) -> tuple[list[dict], tuple]:
        raw, sig = _tail(self.team_dir / "bus.jsonl")
        edits = self.team_dir / "edits.jsonl"
        try:
            est = edits.stat()
            sig = (sig, est.st_ino, est.st_size, est.st_mtime_ns)
        except OSError:
            sig = (sig,)
        key = str(self.team_dir)
        hit = _BUS.get(key)
        if hit and hit[0] == sig:
            return hit[1], sig
        out = self._resolve(_fold_edits(raw, self.team_dir))
        _BUS[key] = (sig, out)
        return out, sig

    @staticmethod
    def _resolve(rows: list[dict]) -> list[dict]:
        parents = {r["id"]: r["thread"] for r in rows if r.get("id") and r.get("thread")}
        if not parents:
            return rows
        out = []
        for r in rows:
            t = r.get("thread")
            if t in parents:
                seen = {t}
                while t in parents and parents[t] not in seen:
                    t = parents[t]
                    seen.add(t)
                r = {**r, "thread": t}
            out.append(r)
        return out

    def messages(self, channel: str | None = None, dm: tuple[str, str] | None = None,
                 include_plumbing: bool = False, limit: int | None = None) -> list[dict]:
        """A channel's posts, or the direct messages between two parties.

        Thread replies are included; a client groups them under their root
        by `thread`.
        """
        rows = self.bus()
        if not include_plumbing:
            rows = [r for r in rows if r.get("from") not in PLUMBING_SENDERS]
        if channel:
            rows = [r for r in rows if r.get("channel") == channel]
        elif dm:
            a, b = dm
            rows = [r for r in rows if not r.get("channel")
                    and {r.get("from"), r.get("to")} == {a, b}]
        return rows[-limit:] if limit else rows

    def conversations(self) -> list[tuple[str, str]]:
        """Every pair that has exchanged direct messages, the user's first."""
        def pairs():
            found = {tuple(sorted((r.get("from"), r.get("to")))) for r in self.bus()
                     if not r.get("channel") and r.get("from") and r.get("to")
                     and r.get("from") not in PLUMBING_SENDERS}
            return sorted(found, key=lambda p: (0 if "user" in p else 1, p))
        return list(self._from_bus("conversations", pairs))

    def mail(self, who: str, since: str | None = None) -> list[dict]:
        """What reached `who`, a person on the roster's `people` (or "user"):
        direct messages to them, posts that mention them, and replies in
        threads they started, oldest first; only those after `since` (a
        message id or a "YYYY-MM-DD HH:MM:SS" time) when given. Nothing wakes
        a person, so this is how they catch up."""
        rows = self.bus()
        mine = {r.get("id") for r in rows if r.get("from") == who}
        out = [r for r in rows if r.get("from") != who and (
            r.get("to") == who or who in (r.get("mentions") or ())
            or (r.get("thread") and r.get("thread") in mine))]
        if since:
            ids = [r.get("id") for r in rows]
            if since in ids:
                after = {r.get("id") for r in rows[ids.index(since) + 1:]}
                out = [r for r in out if r.get("id") in after]
            else:
                out = [r for r in out if str(r.get("ts") or "") > since]
        return out

    def thread(self, root_id: str) -> list[dict]:
        rows = self.bus()
        return [r for r in rows if r.get("id") == root_id or r.get("thread") == root_id]

    def roots(self) -> dict[str, str]:
        """Each reply's id -> the first message of its thread."""
        def build():
            return {r["id"]: r["thread"] for r in self.bus() if r.get("id") and r.get("thread")}
        return self._from_bus("roots", build)

    def reply_counts(self) -> dict[str, int]:
        def count():
            out: dict[str, int] = {}
            for r in self.bus():
                if r.get("thread"):
                    out[r["thread"]] = out.get(r["thread"], 0) + 1
            return out
        return dict(self._from_bus("reply_counts", count))

    def _from_bus(self, what: str, compute):
        """What `compute` derives from the bus, worked out again only when
        the bus changes. Shared between callers: copy it before changing it."""
        sig = self.bus_signature()
        key = (str(self.team_dir), what)
        hit = _BUS.get(key)
        if hit and hit[0] == sig:
            return hit[1]
        out = compute()
        _BUS[key] = (sig, out)
        return out

    # --- the work ------------------------------------------------------------------

    def tasks(self) -> list[dict]:
        try:
            return sorted((dict(t) for t in self._task_log()[1].values()),
                          key=lambda t: t.get("updated_at") or "", reverse=True)
        except Exception:
            return []

    def _task_log(self) -> tuple[list[dict], dict[str, dict]]:
        """The task log's entries and the state they fold into, read again
        only when the log changes: one refresh of the app wanted them five
        times. Shared between callers: do not change them."""
        from . import tasks as tasks_lib
        try:
            st = tasks_lib.path(self.team_dir).stat()
            sig = (st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError:
            return [], {}
        key = (str(self.team_dir), "tasks")
        hit = _BUS.get(key)
        if hit and hit[0] == sig:
            return hit[1]
        entries = tasks_lib.read(self.team_dir)
        out = (entries, tasks_lib.fold(entries))
        _BUS[key] = (sig, out)
        return out

    def tasks_signature(self) -> tuple:
        """Changes when the tasks, the roster or a non-tool-call event does:
        for caching what is worked out from them (task_tree, task_usage)."""
        key = [self.events_signature()]
        for f in ("tasks.jsonl", "roster.json"):
            try:
                st = (self.team_dir / f).stat()
                key.append((st.st_mtime_ns, st.st_size))
            except OSError:
                key.append(None)
        return tuple(key)

    def task_history(self, task_id: str) -> list[dict]:
        """Every change to one task, oldest first."""
        from . import tasks as tasks_lib
        return [e for e in tasks_lib.read(self.team_dir) if e.get("id") == task_id]

    def task_overlaps(self, task_id: str) -> list[dict]:
        """Other open tasks that expect to write where this one does."""
        from . import tasks as tasks_lib
        state = tasks_lib.snapshot(self.team_dir)
        return tasks_lib.overlaps(state, state[task_id]) if task_id in state else []

    def reviews(self) -> list[dict]:
        return _jsonl(self.team_dir / "reviews.jsonl")

    def finding_answers(self) -> list[dict]:
        """Authors' answers to review findings (answer_finding), oldest first."""
        return _jsonl(self.team_dir / "finding_answers.jsonl")

    def review_defects(self, days: float = 7, now: float | None = None) -> dict:
        """What first reviews found, lately: the round-1 findings of the
        last `days`, by author and axis, and how many the author answered.

            {"days", "findings", "answered", "untagged",
             "rows": [{"author", "axis", "findings", "answered"}]}

        "untagged" counts reviews in the window that asked for changes with
        findings only as text, which cannot be counted by axis."""
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S",
                               time.localtime((now or time.time()) - days * 86400))
        answered = {(a.get("task_id"), a.get("finding_id")) for a in self.finding_answers()}
        rows: dict[tuple[str, str], dict] = {}
        untagged = 0
        for r in self.reviews():
            if str(r.get("ts") or "") < cutoff:
                continue
            found = r.get("finding_list") or []
            if not found:
                untagged += r.get("verdict") == "changes_requested" and bool(r.get("findings"))
                continue
            for f in found:
                if f.get("round") != 1:
                    continue
                key = (r.get("author") or "?", f.get("axis") or "(none)")
                row = rows.setdefault(key, {"author": key[0], "axis": key[1],
                                            "findings": 0, "answered": 0})
                row["findings"] += 1
                row["answered"] += (r.get("task_id"), f.get("id")) in answered
        out = sorted(rows.values(), key=lambda x: (-x["findings"], x["author"], x["axis"]))
        return {"days": days, "findings": sum(x["findings"] for x in out),
                "answered": sum(x["answered"] for x in out), "untagged": untagged, "rows": out}

    def events(self, kind: str | None = None) -> list[dict]:
        """The event log, or one kind of event from it. Asking for one kind
        (other than tool calls) costs only what was appended since the last
        read; everything, or the tool calls, reads the whole file, which on
        a busy team is hundreds of megabytes. For what an agent did lately,
        activity()."""
        if kind is None or kind == TOOL_CALL:
            rows = _jsonl(self.team_dir / "events.jsonl")
            return [r for r in rows if kind is None or r.get("event") == kind]
        return [dict(r) for r in self._events() if r.get("event") == kind]

    def _events(self) -> list[dict]:
        """Every event but the tool calls. Shared: do not change the rows."""
        return _tail(self.team_dir / "events.jsonl", without=TOOL_CALL)[0]

    def events_signature(self) -> tuple:
        """Changes when an event other than a tool call is recorded: for
        caching what is worked out from turns, failures and the like."""
        return _tail(self.team_dir / "events.jsonl", without=TOOL_CALL)[1]

    def _from_events(self, what: str, compute):
        """What `compute` derives from the events, worked out again only
        when one that is not a tool call is recorded. Shared between
        callers: copy it before changing it."""
        sig = self.events_signature()
        key = (str(self.team_dir), "events", what)
        hit = _BUS.get(key)
        if hit and hit[0] == sig:
            return hit[1]
        out = compute()
        _BUS[key] = (sig, out)
        return out

    def activity(self, agent: str, limit: int = 120) -> list[dict]:
        """The agent's latest events, tool calls included, oldest first.
        Read from the end of the log, so its length does not matter."""
        out = []
        needle = json.dumps(agent).encode()
        for row in logtail.newest(self.team_dir / "events.jsonl", contains=needle):
            if row.get("agent") == agent:
                out.append(row)
                if len(out) >= limit:
                    break
        return out[::-1]

    def norms(self) -> str:
        try:
            return (self.team_dir / "NORMS.md").read_text(encoding="utf-8")
        except OSError:
            return ""

    def task_usage(self) -> dict[str, dict]:
        """Tokens spent on each task, estimated from the turns: {task_id:
        {turns, input_tokens, output_tokens, tokens, direct, inferred,
        agents: {agent: tokens}}}.

        A turn woken by a message naming tasks counts toward them ("direct",
        split evenly). Any other turn counts toward the task its agent owned
        and was working (claimed, running, review) when the turn ended
        ("inferred", split evenly if it had several). Turns with neither are
        nobody's. An estimate, and labelled as one.
        """
        active_states = {"claimed", "running", "review"}
        spans: dict[str, list[tuple[float, float, str]]] = {}  # agent -> [(start, end, task)]
        state: dict[str, dict] = {}
        open_since: dict[str, tuple[str, float]] = {}            # task -> (agent, start)
        for rec in self._task_log()[0]:
            tid, ts = rec["id"], instant(rec.get("ts"))
            if ts is None:
                continue
            cur = state.setdefault(tid, {})
            for k in ("owner", "status"):
                if k in rec:
                    cur[k] = rec[k]
            was = open_since.pop(tid, None)
            if was:
                spans.setdefault(was[0], []).append((was[1], ts, tid))
            if cur.get("owner") and cur.get("status") in active_states:
                open_since[tid] = (cur["owner"], ts)
        for tid, (agent, start) in open_since.items():
            spans.setdefault(agent, []).append((start, float("inf"), tid))
        out: dict[str, dict] = {}

        def split(ev, n):
            """A turn's (input, output, total) tokens, for each of n tasks."""
            inp = int(ev.get("input_tokens") or 0) * (1 / n)
            outp = int(ev.get("output_tokens") or 0) * (1 / n)
            return round(inp), round(outp), round(inp + outp)

        def add(tid, agent, turns, each, how):
            u = out.setdefault(tid, {"turns": 0, "input_tokens": 0, "output_tokens": 0,
                                     "tokens": 0, "direct": 0, "inferred": 0, "agents": {}})
            inp, outp, both = each
            u["turns"] += turns
            u["input_tokens"] += inp
            u["output_tokens"] += outp
            u["tokens"] += both
            u[how] += turns
            u["agents"][agent] = u["agents"].get(agent, 0) + both

        unnamed: dict[str, list[tuple[float, dict]]] = {}        # agent -> [(ts, turn)]
        for ev in self._events():
            if ev.get("event") != "turn":
                continue
            agent, ts = ev.get("agent"), instant(ev.get("ts"))
            if ts is None:
                continue
            named = [t for t in ((ev.get("trigger") or {}).get("task_ids") or []) if t]
            if named:
                for t in named:
                    add(t, agent, 1, split(ev, len(named)), "direct")
            elif agent in spans:
                unnamed.setdefault(agent, []).append((ts, ev))
        # A turn gives each task its agent was working the same amount, so a
        # task's share is a difference of running totals over its span.
        # Comparing every turn with every span took five seconds on a team
        # of 25,000 turns and 3,000 tasks, again after each turn.
        for agent, turns in unnamed.items():
            turns.sort(key=lambda x: x[0])
            mine = [s for s in spans[agent] if s[0] <= s[1]]
            starts, ends = sorted(s[0] for s in mine), sorted(s[1] for s in mine)
            totals = [(0, 0, 0)]
            for ts, ev in turns:
                n = bisect.bisect_right(starts, ts) - bisect.bisect_left(ends, ts)
                if n:
                    totals.append(tuple(map(sum, zip(totals[-1], split(ev, n)))))
                else:
                    totals.append(totals[-1])
            at = [ts for ts, _ in turns]
            for start, end, tid in mine:
                lo, hi = bisect.bisect_left(at, start), bisect.bisect_right(at, end)
                if hi > lo:
                    add(tid, agent, hi - lo,
                        tuple(b - a for a, b in zip(totals[lo], totals[hi])), "inferred")
        return out

    def task_tree(self, usage: dict | None = None) -> dict:
        """{"levels": [names], "nodes": {id: {children, level, depth, path,
        done, total, archived_by, tokens}}}: the shape of the work, with each
        task's tokens summed over everything under it. `usage` is
        task_usage(), from a caller that has it already."""
        from . import tasks as tasks_lib
        shape = tasks_lib.tree(self.team_dir, self._task_log()[1])
        usage = self.task_usage() if usage is None else usage
        memo: dict[str, int] = {}

        def tokens(tid, stack=()):
            if tid in memo:
                return memo[tid]
            n = (usage.get(tid) or {}).get("tokens", 0)
            for c in shape.get(tid, {}).get("children", []):
                if c not in stack:
                    n += tokens(c, stack + (tid,))
            memo[tid] = n
            return n
        for tid, node in shape.items():
            node["tokens"] = tokens(tid)
        return {"levels": tasks_lib.level_names(self.team_dir), "nodes": shape}

    def avatars(self) -> dict[str, str]:
        from . import actions
        return actions.avatars(self.team_dir)

    def memory_stats(self, agent: str) -> list[dict]:
        """One agent's memories with their history: [{name, description,
        created, saved, revisions, reads, last_read, known_since}]."""
        from . import memory_log
        store = memory_log.open_store(self.team_dir, agent)
        try:
            entries = memory_log.entries(store)
        finally:
            store.close()
        st = memory_log.stats(self.team_dir, agent, entries)
        return [{"name": e.name, "description": e.description, **st.get(e.name, {})}
                for e in entries]

    def recall_stats(self, agent: str, days: int = 14) -> dict:
        """How recall has gone for one agent, from its `recall`, `recall_miss`,
        `recall_used` and `recall_ignored` events: {"enabled", "days": [{"day",
        "wakes", "offered", "memories", "hints", "errors", "misses"}] for the
        last `days` days (oldest first, empty days included), "memories":
        {name: {"offered", "hinted", "missed", "last_offered", "used",
        "ignored", "overruled"}} over all time, "misses": the last ten misses,
        newest first, "ignored": likewise, corrections that restated a memory
        the agent had been shown, and "checks": totals of the sampled checks by
        verdict}."""
        import datetime
        from . import recall as recall_lib
        today = datetime.date.today()
        span = [(today - datetime.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
        per_day = {d: {"day": d, "wakes": 0, "offered": 0, "memories": 0, "hints": 0,
                       "errors": 0, "misses": 0} for d in span}
        per_mem: dict[str, dict] = {}
        misses, ignored = [], []
        checks = {"used": 0, "ignored": 0, "overruled": 0, "na": 0}

        def mem(name):
            return per_mem.setdefault(name, {"offered": 0, "hinted": 0, "missed": 0,
                                             "last_offered": None, "used": 0, "ignored": 0,
                                             "overruled": 0})
        for e in self._events():
            if e.get("agent") != agent or e.get("event") not in ("recall", "recall_miss", "recall_used",
                                                                 "recall_ignored"):
                continue
            if e["event"] == "recall_used":
                verdict = e.get("verdict")
                if verdict in checks:
                    checks[verdict] += 1
                    if verdict != "na":
                        mem(e.get("memory"))[verdict] += 1
                continue
            if e["event"] == "recall_ignored":
                ignored.append(e)
                mem(e.get("memory"))["ignored"] += 1
                continue
            d = per_day.get(str(e.get("ts") or "")[:10])
            if e["event"] == "recall_miss":
                misses.append(e)
                if e.get("memory"):
                    mem(e["memory"])["missed"] += 1
                if d:
                    d["misses"] += 1
                continue
            picked, hints = e.get("picked") or [], e.get("hints") or []
            for name in picked:
                m = mem(name)
                m["offered"] += 1
                m["last_offered"] = e.get("ts")
            for name in hints:
                mem(name)["hinted"] += 1
            if d:
                d["wakes"] += 1
                d["offered"] += bool(picked)
                d["memories"] += len(picked)
                d["hints"] += bool(hints) and not picked
                d["errors"] += bool(e.get("error"))
        return {"enabled": recall_lib.config(self.team_dir) is not None,
                "days": list(per_day.values()), "memories": per_mem,
                "misses": [{k: e.get(k) for k in ("ts", "memory", "correction", "learned")}
                           for e in reversed(misses[-10:])],
                "ignored": [{k: e.get(k) for k in ("ts", "memory", "correction")}
                            for e in reversed(ignored[-10:])],
                "checks": checks}

    def memories(self, agent: str) -> list[dict]:
        """One agent's memories as saved: [{name, description, content}],
        with what the provenance header says split out as "when", "why"
        and "body", and what the memory says about itself: "pinned",
        "kind", "triggers". Raises LookupError for an agent not on the roster."""
        from . import memory as memory_lib
        from . import memory_log, memory_meta
        from . import triggers as triggers_lib
        store = memory_log.open_store(self.team_dir, agent)
        try:
            out = []
            for e in store.index():
                content = store.read(e.name) or ""
                when, why, body = memory_lib.extract_provenance(content)
                out.append({"name": e.name, "description": e.description, "content": content,
                            "when": when, "why": why or "", "body": body,
                            "pinned": memory_meta.pinned(content),
                            "kind": memory_meta.kind(content),
                            "triggers": triggers_lib.of(content)})
            return out
        finally:
            store.close()

    def memory_review_queued(self, agent: str) -> bool:
        """Whether a review of this agent's memories is waiting to run."""
        from . import distill_queue
        return any(r.get("action") == "review" and r.get("agent") == agent
                   for r in distill_queue.pending(self.team_dir))

    def memory_archive(self, agent: str) -> list[dict]:
        from . import memory_log
        return memory_log.archived(self.team_dir, agent)

    def norm_candidates(self) -> list[dict]:
        """The same lesson in several agents' memories: candidates for NORMS.md."""
        from . import memory_log
        return memory_log.norm_candidates(self.team_dir, memory_log.everything(self.team_dir))

    # --- who is doing what now ------------------------------------------------------------

    def supervisor(self) -> dict | None:
        from . import heartbeat
        try:
            return heartbeat.running(self.team_dir)
        except Exception:
            return None

    def stopped(self) -> str | None:
        try:
            return (self.team_dir / ".stop").read_text(encoding="utf-8").strip() or "stopped"
        except OSError:
            return None

    def needs_you(self) -> list[dict]:
        """What is waiting on a person, oldest first; empty when nothing is.

        Each row has "kind" and "ts", and points at where to deal with it:

            stopped   the team is stopped: "reason"
            question, blocker
                      a message to the operator with no reply yet: "id",
                      "from", "content", "channel" or "dm", "task_id", and
                      "key", which clears it: its id, or for a message
                      written before messages had ids, one made from it
            task      an open task the operator owns: "id", "title", "status",
                      and where it is discussed when it says: "channel",
                      "thread", "origin" (see ateam.tasks)
            stuck     a task an agent marked blocked: the same, plus "owner"
            duty      a standing duty missing its runs (ateam.duties): the
                      same, plus "every", "missed", "last_done" and "reason"

        Only those kinds of message count, not ordinary mail: whether a
        report is really a question is not something to guess from its text.

        A message is cleared by the reply that answers it, and by
        actions.clear_waiting. A reply answers the latest message still
        open, in the same place (the same thread, or the same channel or
        conversation outside any thread), from each agent it is addressed
        to: the agent a direct message is to, an agent it mentions, an agent
        the channel wakes on every post. Failing that, it answers the
        message whose thread it is in. So one reply answers one question
        from an agent, and an earlier one waits for a reply of its own.
        Posting something else in a channel does not answer what was asked
        there, and nor does a reply in another thread; any reply in the
        same conversation used to, so a question could leave the list
        unanswered and unseen.

        A notice that an agent is failing (its "failing" field), a blocker
        from the supervisor, clears once that agent's turn works, and counts
        whoever it was addressed to: it is the supervisor telling a person
        the team cannot work, so an escalation only ever sent to a manager
        still reaches the operator. Any other message -- a question, or one
        not from the supervisor -- that merely carries a "failing" field
        counts only its addressee.
        """
        from . import tasks as tasks_lib
        rows = []
        reason = self.stopped()
        if reason:
            rows.append({"kind": "stopped", "reason": reason, "ts": ""})
        operator = self.operator()
        names = {"user", operator.get("name"), *operator.get("handles", [])} - {"", None}
        cleared = {r.get("id") for r in _jsonl(self.team_dir / CLEARED)}
        last_turn = self._last_turns()
        chans = self.channels()
        waiting = []
        answered: set[int] = set()              # by place in the log: ts is to the second
        asked: dict[str, int] = {}              # a question's id -> its place in the log
        still: dict[tuple, list[int]] = {}      # (where, who asked) -> theirs not yet answered
        for n, m in enumerate(self.bus()):
            sender = m.get("from")
            where = (("channel", m["channel"]) if m.get("channel")
                     else ("dm", m.get("to") if sender == "user" else sender))
            place = ("thread", m["thread"]) if m.get("thread") else where
            if sender == "user":
                if m.get("deleted"):
                    continue
                if m.get("channel"):
                    to = set(m.get("mentions") or []) | set(
                        (chans.get(m["channel"]) or {}).get("wake") or [])
                else:
                    to = {m.get("to")}
                found = False
                for who in to:
                    mine = still.get((place, who)) or []
                    while mine:
                        k = mine.pop()
                        if k not in answered:
                            answered.add(k)
                            found = True
                            break
                # In a question's own thread, and answering nothing later in it.
                if not found and m.get("thread") in asked:
                    answered.add(asked[m["thread"]])
            elif m.get("kind") in ("question", "blocker") and (
                    m.get("to") in names or names & set(m.get("mentions") or [])
                    # A supervisor blocker that an agent is failing (its
                    # "failing" field) is plumbing telling a person the team
                    # cannot work, not one agent asking another. It surfaces
                    # whoever it was sent to, because the agent it names may
                    # be the very one who would have relayed it: sent only to
                    # a manager, an unanswered escalation used to reach nobody
                    # but the manager. Nothing else qualifies -- the
                    # supervisor's escalation is always a blocker, so a
                    # question carrying "failing" is still an agent's own and
                    # waits on its addressee as usual.
                    or (m.get("kind") == "blocker"
                        and sender in PLUMBING_SENDERS and m.get("failing"))):
                waiting.append((n, m, where))
                still.setdefault((place, sender), []).append(n)
                if m.get("id"):
                    asked[m["id"]] = n
        for n, m, where in waiting:
            key = m.get("id") or _key(m)
            if n in answered or key in cleared:
                continue
            if last_turn.get(m.get("failing"), {}).get("event") == "turn":
                continue
            rows.append({"kind": m["kind"], "ts": m.get("ts") or "", "id": m.get("id"), "key": key,
                         "from": m.get("from"), "content": m.get("content"),
                         "task_id": m.get("task_id"), where[0]: where[1],
                         "thread": m.get("thread")})
        for t in self.tasks():
            status = t.get("status")
            if status in tasks_lib.TERMINAL or t.get("archived"):
                continue
            row = {"id": t["id"], "title": t.get("title"), "status": status,
                   "ts": t.get("updated_at") or "", "channel": t.get("channel"),
                   "thread": t.get("thread"), "origin": t.get("origin")}
            if t.get("owner") in names and status not in tasks_lib.PAUSED:
                rows.append({"kind": "task", **row})
            elif status == "blocked":
                rows.append({"kind": "stuck", "owner": t.get("owner"), **row})
            elif t.get("every") and status not in tasks_lib.PAUSED:
                # A duty missing its runs: twice running not done, or a run
                # nothing delivered. One miss is the owner's to handle.
                late = duties_lib.late(t) if not reason else None
                if (t.get("missed") or 0) >= 2 or late:
                    rows.append({"kind": "duty", "owner": t.get("owner"),
                                 "every": t.get("every"), "missed": t.get("missed") or 0,
                                 "last_done": t.get("last_done"),
                                 "reason": late or f"{t.get('missed')} runs in a row not done",
                                 **row})
        return sorted(rows, key=lambda r: _epoch(r["ts"]) or 0)

    def _last_turns(self) -> dict[str, dict]:
        """{agent: its latest "turn" or "failure" event}."""
        def build():
            last: dict[str, dict] = {}
            for e in self._events():
                if e.get("event") in ("turn", "failure") and e.get("agent"):
                    last[e["agent"]] = e
            return last
        return self._from_events("last_turns", build)

    def _spans(self) -> dict[str, dict]:
        """{agent: {"spans": [(start, end)] of its turns, "busy_s": their sum,
        "ordered": whether each ended no earlier than the one before}}."""
        def build():
            out: dict[str, dict] = {}
            for e in self._events():
                if e.get("event") not in ("turn", "failure") or not e.get("agent"):
                    continue
                end, dur = _epoch(e.get("ts")), e.get("duration_s")
                if end is None or not isinstance(dur, (int, float)) or dur <= 0:
                    continue
                a = out.setdefault(e["agent"], {"spans": [], "busy_s": 0.0, "ordered": True})
                if a["spans"] and end < a["spans"][-1][1]:
                    a["ordered"] = False            # a clock set back, or a log put together
                a["spans"].append((end - dur, end))
                a["busy_s"] += dur
            return out
        return self._from_events("spans", build)

    def presence(self) -> dict[str, dict]:
        """{agent: {"state", "since", "detail"}}.

        state is one of: running (a turn in flight), distilling (a turn
        saving what it learned to memory, before a cycle or on its own;
        detail says which), held (mail is waiting
        and the hop budget is spent; the user's messages still wake it),
        failing (its last turn failed), idle (supervisor up, nothing
        running), offline (no supervisor is running, so nothing will wake it).
        """
        running = self.supervisor()
        held = set((running or {}).get("held") or [])
        hops = (running or {}).get("hops") or {}
        inflight = _json(self.team_dir / "inflight.json", {})
        distilling = _json(self.team_dir / "distilling.json", {}) if running else {}
        last = self._last_turns()
        out = {}
        for agent in self.agents():
            t = inflight.get(agent) if isinstance(inflight, dict) else None
            if isinstance(t, dict) and isinstance(t.get("distill"), dict):
                cycling = t["distill"].get("action") == "cycle"
                out[agent] = {"state": "distilling", "since": t.get("ts"),
                              "detail": "before a cycle" if cycling else ""}
            elif isinstance(distilling, dict) and agent in distilling:
                out[agent] = {"state": "distilling", "since": distilling[agent],
                              "detail": "before a cycle"}
            elif isinstance(inflight, dict) and agent in inflight:
                t = inflight[agent]
                out[agent] = {"state": "running", "since": t.get("ts"),
                              "detail": ", ".join((t.get("trigger") or {}).get("senders", []))}
            elif agent in held:
                window = hops.get("window_s")
                out[agent] = {"state": "held", "since": None,
                              "detail": f"hop budget: {hops.get('used')} of {hops.get('max')} wakes"
                                        + (f" in the last {window / 60:g} min" if window else "")}
            elif last.get(agent, {}).get("event") == "failure":
                out[agent] = {"state": "failing", "since": last[agent].get("ts"),
                              "detail": (last[agent].get("error") or "")[:200]}
            elif running:
                out[agent] = {"state": "idle", "since": last.get(agent, {}).get("ts"),
                              "detail": ""}
            else:
                out[agent] = {"state": "offline", "since": None, "detail": ""}
        return out

    def quiet_mail(self, days: float = 7, now: float | None = None) -> dict:
        """What channel membership costs: mail a wake carried that did not
        ask for the agent, from the `quiet` each turn's trigger records.

        {"days", "turns", "turns_with_quiet", "msgs", "bytes", "deferred",
         "est_tokens", "input_tokens", "share",
         "channels": {name: {"msgs", "bytes"}} (bytes only, largest first),
         "agents": {name: {"msgs", "bytes", "turns"}}}

        est_tokens is bytes / 4. share is est_tokens over the uncached input
        tokens of the same turns, the first read only: the mail then stays
        in the agent's context, re-read at the cached rate until compaction.
        """
        now = time.time() if now is None else now
        out = {"days": days, "turns": 0, "turns_with_quiet": 0, "msgs": 0, "bytes": 0,
               "deferred": 0, "input_tokens": 0}
        channels: dict[str, int] = {}
        agents: dict[str, dict] = {}
        for e in self._events():
            if e.get("event") != "turn":
                continue
            at = _epoch(e.get("ts"))
            if at is None or at < now - days * 86400:
                continue
            out["turns"] += 1
            out["input_tokens"] += e.get("input_tokens") or 0
            q = (e.get("trigger") or {}).get("quiet")
            if not q:
                continue
            out["turns_with_quiet"] += 1
            for k in ("msgs", "bytes", "deferred"):
                out[k] += q.get(k) or 0
            for name, size in (q.get("channels") or {}).items():
                channels[name] = channels.get(name, 0) + size
            a = agents.setdefault(e.get("agent") or "unknown", {"msgs": 0, "bytes": 0, "turns": 0})
            a["msgs"] += q.get("msgs") or 0
            a["bytes"] += q.get("bytes") or 0
            a["turns"] += 1
        out["est_tokens"] = out["bytes"] // 4
        out["share"] = round(out["est_tokens"] / out["input_tokens"], 4) if out["input_tokens"] else None
        out["channels"] = dict(sorted(channels.items(), key=lambda kv: -kv[1]))
        out["agents"] = agents
        return out

    def load(self, now: float | None = None) -> dict[str, dict]:
        """How busy each agent is, so work can go where there is room.

        {agent: {"working": bool, "since": ts of the turn in flight or None,
                 "waiting": waking messages not yet being worked on,
                 "busy": {"hour": share, "day": share},
                 "busy_s": seconds in turns, all time, "turns": all time}}

        A share is the part of the window spent in turns, the turn in flight
        included. Turns are timed from the record, so work an agent did
        outside the supervisor (asked directly in the IDE, say) is not
        counted.
        """
        from .transport import Message
        now = time.time() if now is None else now
        windows = {"hour": 3600.0, "day": 86400.0}
        spans = self._spans()
        inflight = _json(self.team_dir / "inflight.json", {})
        inflight = inflight if isinstance(inflight, dict) else {}
        out = {}
        for agent in self.agents():
            mine = spans.get(agent) or {"spans": [], "busy_s": 0.0, "ordered": True}
            done = mine["spans"]
            turn = inflight.get(agent) if isinstance(inflight.get(agent), dict) else None
            since = turn.get("ts") if turn else None
            start = _epoch(since)
            live = [(start, now)] if start is not None and start < now else []
            busy = {}
            for name, w in windows.items():
                lo = now - w
                spent = sum(max(0.0, min(b, now) - max(a, lo)) for a, b in live)
                # Newest first, and no further back than the window: turns
                # are recorded as they end, so the rest ended before it.
                for a, b in reversed(done):
                    if b < lo and mine["ordered"]:
                        break
                    spent += max(0.0, min(b, now) - max(a, lo))
                busy[name] = round(min(1.0, spent / w), 3)
            waiting = 0
            for line in _lines(self.team_dir / "inbox" / f"{agent}.jsonl"):
                try:
                    m = Message.from_dict(json.loads(line))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                # Mail older than the turn in flight is what it is working on.
                if m.wakes and not (since and (m.ts or "") <= since):
                    waiting += 1
            out[agent] = {"working": bool(turn), "since": since, "waiting": waiting,
                          "busy": busy,
                          "busy_s": round(mine["busy_s"] + sum(b - a for a, b in live)),
                          "turns": len(done)}
        return out

    def models(self) -> dict[str, dict]:
        """{agent: {"model", "effort", "source", "quota", ...}}. "quota" is
        what is known of the model's quota (ateam.quota.for_model), with
        "low" when under the roster's "quota_low" (0.2 unless set) left."""
        from . import models as models_lib
        from . import pools as pools_lib
        from . import quota as quota_lib
        from . import runner as runner_lib
        out = {}
        doc = self.roster()
        pooled = pools_lib.config(self.team_dir)
        threshold = doc.get("quota_low", quota_lib.LOW)
        for a in doc.get("agents", []):
            m, e, src = models_lib.resolve(self.team_dir, a["name"], a.get("model"), a.get("effort"))
            q = quota_lib.for_model(self.team_dir, m)
            if q:
                q["low"] = quota_lib.low(q, threshold)
                q["pools"] = pools_lib.of(pooled, m)
            # available: False means the configured runner will refuse it,
            # None that it cannot say (or that the runner's default is used).
            out[a["name"]] = {"model": m, "effort": e, "source": src,
                              "available": runner_lib.model_available(
                                  m, e, team_dir=self.team_dir),
                              # what an override falls back to when it expires
                              "roster_model": a.get("model"),
                              "roster_available": runner_lib.model_available(
                                  a.get("model"), a.get("effort"), team_dir=self.team_dir),
                              "quota": q}
        return out

    def runtime_models(self) -> dict:
        """{"runner", "models"}: the runner this team's supervisor would use
        (its roster's "supervisor" block, else the environment) and the
        models it can run, or None for "models" when it cannot say."""
        from . import runner as runner_lib
        cls = runner_lib.runner_class(team_dir=self.team_dir)
        return {"runner": getattr(cls, "label", None),
                "models": runner_lib.list_models(team_dir=self.team_dir)}

    # --- search ------------------------------------------------------------------------------

    def search(self, query: str, limit: int = 50) -> list[dict]:
        """Case-insensitive substring search over messages, tasks and norms.
        A message's id, or msg:<id> as agents write it, finds that message
        first."""
        q = (query or "").strip().lower()
        if not q:
            return []
        hits = []
        gone = {n for n, c in self.channels().items() if c.get("deleted")}
        mid = q.removeprefix("msg:")
        for r in reversed(self.bus()):
            if r.get("from") in PLUMBING_SENDERS or r.get("channel") in gone:
                continue
            if r.get("id") == mid:
                hits.insert(0, {"type": "message", "item": r})
            elif q in (r.get("content") or "").lower():
                hits.append({"type": "message", "item": r})
        for t in self.tasks():
            text = " ".join(str(t.get(k) or "") for k in ("id", "title", "note", "project", "owner"))
            if q in text.lower():
                hits.append({"type": "task", "item": t})
        for line in self.norms().splitlines():
            if q in line.lower():
                hits.append({"type": "norm", "item": {"text": line}})
        return hits[:limit]


def _fold_edits(rows: list[dict], team_dir) -> list[dict]:
    """Messages as they now stand: the operator's edits (actions.edit_message)
    applied, each marked "edited" with when; a deleted one "deleted", with
    no text. bus.jsonl keeps them as sent."""
    edits = _jsonl(Path(team_dir) / "edits.jsonl")
    if not edits:
        return rows
    last: dict[str, dict] = {}
    for e in edits:
        if e.get("id"):
            prev = last.get(e["id"], {})
            last[e["id"]] = {**prev, **e, "n": prev.get("n", 0) + 1}
    out = []
    for r in rows:
        e = last.get(r.get("id"))
        if e and r.get("from") == "user":
            r = {**r, "edited": e["ts"]}
            if e.get("deleted"):
                r.update(content="", deleted=e["ts"])
            elif "content" in e:
                r["content"] = e["content"]
        out.append(r)
    return out


class Feed:
    """What has been appended to the record since the last poll.

    Follows the append-only logs by byte offset (bus, tasks, reviews,
    events) and notices when the snapshot files change (inflight,
    channels, roster, the heartbeat). A log that shrinks -- rotated or
    rewritten -- is read again from the start.

    With tool_calls=False the tool calls are left out. A working team
    records several a second, and a page that looks again at each one does
    nothing else.
    """
    LOGS = ("bus.jsonl", "tasks.jsonl", "reviews.jsonl", "events.jsonl", "edits.jsonl")
    SNAPSHOTS = ("inflight.json", "distilling.json", "channels.json", "roster.json", "supervisor.json",
                 "models.jsonl", ".stop")

    def __init__(self, team_dir, from_start: bool = False, tool_calls: bool = True):
        self.team_dir = Path(team_dir)
        self.tool_calls = tool_calls
        self.offsets: dict[str, int] = {}
        self.stamps: dict[str, tuple] = {}
        if not from_start:
            for name in self.LOGS:
                self.offsets[name] = self._size(name)
            for name in self.SNAPSHOTS:
                self.stamps[name] = self._stamp(name)

    def _size(self, name) -> int:
        try:
            return (self.team_dir / name).stat().st_size
        except OSError:
            return 0

    def _stamp(self, name) -> tuple:
        try:
            st = (self.team_dir / name).stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return ()

    def poll(self) -> list[dict]:
        """[{"stream": "bus"|"tasks"|..., "item": row}] and
        [{"stream": "changed", "item": {"file": name}}] for snapshot files."""
        out = []
        for name in self.LOGS:
            p = self.team_dir / name
            size = self._size(name)
            start = self.offsets.get(name, 0)
            if size < start:
                start = 0
            if size > start:
                with p.open("rb") as f:
                    f.seek(start)
                    chunk = f.read(size - start)
                # Only whole lines: a writer may be mid-line.
                cut = chunk.rfind(b"\n") + 1
                quiet = name == "events.jsonl" and not self.tool_calls
                for line in chunk[:cut].splitlines():
                    if quiet and line.find(_TOOL_CALL_LINE, 0, logtail.HEAD) != -1:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if quiet and isinstance(row, dict) and row.get("event") == TOOL_CALL:
                        continue
                    out.append({"stream": name.split(".")[0], "item": row})
                self.offsets[name] = start + cut
            else:
                self.offsets[name] = start
        for name in self.SNAPSHOTS:
            stamp = self._stamp(name)
            if stamp != self.stamps.get(name, ()):
                self.stamps[name] = stamp
                out.append({"stream": "changed", "item": {"file": name}})
        return out
