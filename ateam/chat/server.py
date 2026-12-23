"""a-team's server: the record over HTTP, operator actions, and a live feed.

    python -m ateam.chat                       # every team under ~/a-teams
    python -m ateam.chat --teams-root DIR      # or another root
    python -m ateam.chat --team-dir PATH       # or a team directory directly

Binds to 127.0.0.1 (or --host) and prints a URL with a one-time token
(--open also opens it; with --no-open or ATEAM_TOKEN it prints where the
token is instead, so a service's log does not carry it); the browser keeps it as a cookie. Every API call needs it, every state-changing call must be
JSON (which a cross-site form cannot send), and the Host header must be a
name this server answers to (see Handler._local) -- this server can post as
you to a team of agents with shells, so a web page you happen to have open
must not be able to.

Reads go through ateam.record, changes through ateam.actions; nothing
here parses or writes the team's files itself.
"""
import argparse
import gzip
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ateam import actions, scope, starter
from ateam import roster as roster_lib
from ateam.record import Feed, Record

from . import people
from .teams import Team, discover

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "ateam"
UPLOAD_BYTES = 30_000_000        # a JSON body carrying a base64 picture or attachment
UPLOAD_PATHS = ("/api/attach", "/api/avatar")


class Forbidden(Exception):
    """Someone with a link of their own asked for what only the operator may."""


#: All someone other than the operator can reach, so a new endpoint starts closed.
PERSON_GET = {"/api/teams", "/api/state", "/api/messages", "/api/artifact", "/api/tasks",
              "/api/task", "/api/search", "/api/models", "/api/activity", "/api/wiki",
              "/api/events", "/api/file", "/api/avatar", "/api/mail"}
PERSON_POST = {"/api/post", "/api/task", "/api/attach", "/api/bookmarks", "/api/message"}


def epoch(ts) -> float | None:
    """The record's timestamps carry no zone (or are UTC ISO, for tasks).
    The page is told the instant ("t"), so it can show any zone the person
    picks."""
    from ateam.record import instant
    return instant(ts)


def stamped(rows):
    for r in rows:
        if isinstance(r, dict) and r.get("ts") and "t" not in r:
            r["t"] = epoch(r["ts"])
    return rows


class Shared:
    """One working-out at a time, shared by everyone who asked for it.

    Whoever asks while one is under way waits for the next, which begins
    after they asked, so nobody is handed an answer older than their
    question; and however many are waiting, that next one runs once. Ten
    tabs refreshing together cost two, not ten at once, each slower for
    the others.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._running = False
        self._done = 0                  # how many have finished
        self._last = (None, None)       # (value, error) of the latest

    def get(self, compute):
        with self._cond:
            want = self._done + (2 if self._running else 1)
            while self._done < want and self._running:
                self._cond.wait()
            if self._done >= want:
                value, error = self._last
                if error is not None:
                    raise error
                return value
            self._running = True
        value = error = None
        try:
            value = compute()
        except Exception as e:
            error = e
        with self._cond:
            self._done += 1
            self._last = (value, error)
            self._running = False
            self._cond.notify_all()
        if error is not None:
            raise error
        return value


class App:
    def __init__(self, teams_root: Path | None, team_dirs: list[Path], author: str):
        self.teams_root = teams_root
        self.team_dirs = team_dirs
        self.owner = author
        self._request = threading.local()
        self.host = "127.0.0.1"         # what serve() bound; the Host check reads it
        self.allow_hosts: set[str] = set()   # names a proxy in front reaches it by
        # A restart for an update passes the token on, so open tabs stay
        # signed in. Taken out of the environment at once: supervisors this
        # app starts inherit it, and an agent with a shell must not be able
        # to post as the operator.
        given = os.environ.pop("ATEAM_TOKEN", "")
        self.token_given = bool(given)   # the operator already has it
        self.token = given or secrets.token_urlsafe(18)
        self._teams: dict[str, Team] = {}
        self._news_cache: dict[str, tuple] = {}
        self._mention_memo: dict[str, tuple] = {}
        self.updating: dict = {"state": "idle", "log": []}
        self.argv: list[str] = []        # main's arguments, for a restart in place
        self.reexec = self._reexec
        self._usage_cache: dict = {}
        self._usage_locks: dict[str, threading.Lock] = {}
        self._states: dict[tuple, Shared] = {}
        self._states_lock = threading.Lock()
        self.refresh()

    @property
    def person(self) -> str | None:
        """Who this request is from, when it is not the operator."""
        return getattr(self._request, "person", None)

    @person.setter
    def person(self, name: str | None) -> None:
        self._request.person = name

    @property
    def author(self) -> str:
        return self.person or self.owner

    def refresh(self) -> dict[str, Team]:
        self._teams = discover(self.teams_root, self.team_dirs)
        return self._teams

    def team(self, name: str) -> Team:
        t = self._teams.get(name) or self.refresh().get(name)
        if t is None:
            raise LookupError(f"no team {name!r}")
        return t

    # --- reads ------------------------------------------------------------------

    def teams(self) -> list[dict]:
        out = []
        for name, t in self.refresh().items():
            rec = Record(t.dir)
            out.append({"name": name, "dir": str(t.dir), "agents": rec.agents(),
                        "supervisor": bool(rec.supervisor()), "stopped": rec.stopped()})
        return out

    def warm(self) -> None:
        """Read every team's logs before anyone asks: after a restart, the
        first page to open waited for all of it."""
        for name in list(self._teams):
            try:
                self.state(name)
            except Exception:
                traceback.print_exc()

    def state(self, team: str, quick: bool = False) -> dict:
        """Everything a page needs to draw the team. Every open tab asks
        again whenever the record changes, so those asking together share
        one answer (Shared); it is the same for everyone who is the same
        person.

        `quick` is what chat needs to draw a conversation, without what is
        worked out from the tasks and the event log ("partial": true): a
        page opens with it and asks for the rest once it is drawn."""
        with self._states_lock:
            shared = self._states.setdefault((team, self.person, quick), Shared())
        return shared.get(lambda: self._state(team, quick))

    def _state(self, team: str, quick: bool = False) -> dict:
        t = self.team(team)
        rec = Record(t.dir)
        presence = {} if quick else rec.presence()
        load = {} if quick else rec.load()
        models = rec.models()
        agents = []
        for a in rec.roster().get("agents", []):
            n = a["name"]
            agents.append({"name": n, "alias": a.get("alias"), "role": a.get("role", ""),
                           "aliases": a.get("aliases") or [],
                           "presence": presence.get(n, {}), "model": models.get(n, {}),
                           "load": load.get(n)})
        sup = rec.supervisor()
        handles = self.my_handles(rec)
        news = self.news(rec, handles)
        return {"team": team, "partial": quick, "author": self.author, "member": bool(self.person),
                "operator": rec.operator(), "operator_author": self.owner,
                "operator_leading_only": rec.operator_leading_only(),
                "mentions_of_user": news["mentions"], "latest": news["latest"],
                "thread_latest": news["threads"],
                "my_handles": sorted(handles),
                "needs_you": [] if quick else rec.needs_you(),
                "agents": agents, "channels": rec.channels(),
                "people": [{k: p[k] for k in ("id", "name", "handles", "about")}
                           for p in roster_lib.people(rec.roster())],
                "conversations": rec.conversations(),
                "tasks": [] if quick else self.tasks(team)[:300],
                "supervisor": sup, "stopped": rec.stopped(),
                "reply_counts": rec.reply_counts(), "avatars": rec.avatars(),
                "task_levels": [] if quick else self.tree(t.dir).get("levels") or [],
                "app_version": _app_version(),
                "installed_version": _installed_version(),
                "server_tz": time.strftime("%Z")}

    #: Thread replies the sidebar is told about, per view: the most recent.
    THREADS_PER_VIEW = 50

    def news(self, rec: Record, handles: set[str]) -> dict:
        """Keyed as the client keys its views ("c:<channel>", "d:<a>,<b>"):
        when each last had something from someone else ("latest"), when an
        agent last addressed the operator there ("mentions": an @ of them,
        or a direct message), and when each thread there last had a reply
        worth reading ("threads": {root: ts}, quiet kinds left out), so a
        channel stays marked while a thread in it is unread. So what arrived
        while nobody was looking still shows. Worked out once per change to
        the record, not once per request."""
        sig = (rec.bus_signature(), frozenset(handles), rec.operator_leading_only())
        cache = self._news_cache
        hit = cache.get(str(rec.team_dir))
        if hit and hit[0] == sig:
            return hit[1]
        said = _handles_re(handles)
        lead = rec.operator_leading_only()
        # Whether each message mentions you, remembered: reading every
        # message's text again for each new one cost more than all the rest.
        memo_handles, memo = self._mention_memo.get(str(rec.team_dir), (None, {}))
        if memo_handles != sig[1]:
            memo = {}
        self._mention_memo[str(rec.team_dir)] = (sig[1], memo)
        mentions, latest, threads = {}, {}, {}
        for m in rec.bus():
            frm = m.get("from")
            if not frm or frm == "user":
                continue
            if m.get("channel"):
                key = f"c:{m['channel']}"
            elif m.get("to"):
                key = "d:" + ",".join(sorted((frm, m["to"])))
            else:
                continue
            if frm == "supervisor" and m.get("to") != "user":
                continue
            latest[key] = m.get("ts")
            if frm == "supervisor":
                continue
            mk = (m.get("id"), hash(m.get("content") or ""), lead)
            hit = memo.get(mk)
            if hit is None:
                hit = memo[mk] = mentions_me(m, handles, said, lead)
            if hit or (not m.get("channel") and m.get("to") == "user"):
                mentions[key] = m.get("ts")
            if m.get("thread") and m.get("kind") not in QUIET_KINDS:
                view = threads.setdefault(key, {})
                view.pop(m["thread"], None)             # most recent last
                view[m["thread"]] = m.get("ts")
        threads = {k: dict(list(v.items())[-self.THREADS_PER_VIEW:]) for k, v in threads.items()}
        out = {"mentions": mentions, "latest": latest, "threads": threads}
        cache[str(rec.team_dir)] = (sig, out)
        return out

    def my_handles(self, rec: Record) -> set[str]:
        """What an @ that means you can say, lowercased: @user, the roster
        operator's handles, and the name you post as. Agents see that name on
        what you post and address you by it, roster operator or not."""
        op = rec.operator()
        names = {"user", op.get("name") or "", *(op.get("handles") or []), self.author or ""}
        return {n.lower() for n in names if roster_lib.is_handle(n)}

    TASK_FIELDS = ("id", "project", "title", "owner", "status", "note", "check_after", "until",
                   "requires_review", "updated_at", "created_at", "created_by", "evidence",
                   "channel", "rank", "deadline", "collaborators", "links",
                   "parent", "level", "priority", "auto_close", "archived",
                   "blocked_by", "writes", "thread", "origin",
                   "every", "run_due", "last_done", "last_note", "missed",
                   "missed_total", "last_missed")

    def tree(self, team_dir) -> dict:
        """Record.task_tree, recomputed only when a turn or the task log changed."""
        return self._cached(team_dir, "tree",
                            lambda: Record(team_dir).task_tree(self.usage(team_dir)),
                            {"levels": [], "nodes": {}})

    def usage(self, team_dir) -> dict:
        """Record.task_usage, recomputed only when a turn or the task log changed."""
        return self._cached(team_dir, "usage", lambda: Record(team_dir).task_usage(), {})

    def _cached(self, team_dir, what, compute, empty):
        # Not the event log's size: that changes with every tool call, and
        # working these out again for each one was most of a refresh.
        slot = f"{team_dir}|{what}"
        # One at a time: the board asks for the state and the tasks together,
        # and both worked these out.
        with self._usage_locks.setdefault(slot, threading.Lock()):
            key = (what, Record(team_dir).tasks_signature())
            hit = self._usage_cache.get(slot)
            if hit and hit[0] == key:
                return hit[1]
            try:
                value = compute()
            except Exception:
                value = empty
            self._usage_cache[slot] = (key, value)
            return value

    def tasks(self, team: str) -> list[dict]:
        t = self.team(team)
        rec = Record(t.dir)
        reviewed = {r.get("task_id") for r in rec.reviews()
                    if r.get("verdict") in ("approved", "waived") and r.get("task_id")}
        usage = self.usage(t.dir)
        nodes = self.tree(t.dir).get("nodes", {})
        return [{k: x.get(k) for k in self.TASK_FIELDS}
                | {"reviewed": x.get("id") in reviewed, "usage": usage.get(x.get("id")),
                   "node": nodes.get(x.get("id")),
                   "t_updated": epoch(x.get("updated_at")), "t_created": epoch(x.get("created_at"))}
                for x in rec.tasks()]

    def task(self, team: str, task_id: str) -> dict:
        """One task with everything about it: its log, its messages, its reviews."""
        t = self.team(team)
        rec = Record(t.dir)
        row = next((x for x in self.tasks(team) if x["id"] == task_id), None)
        if row is None:
            raise LookupError(f"no task {task_id}")
        return {"task": row, "overlaps": rec.task_overlaps(task_id),
                "history": stamped(rec.task_history(task_id)),
                "messages": stamped([m for m in rec.bus() if m.get("task_id") == task_id][-200:]),
                "reviews": stamped([r for r in rec.reviews() if r.get("task_id") == task_id])}

    def messages(self, team: str, q: dict) -> dict:
        rec = Record(self.team(team).dir)
        if q.get("id"):
            # A link to one message (#msg=<id>): the message, so the page
            # can open where it is, its thread if it is a reply.
            m = next((r for r in reversed(rec.bus()) if r.get("id") == q["id"]), None)
            if m is None:
                raise actions.OperatorError(f"no message {q['id']} in this team")
            if m.get("channel") and (rec.channels().get(m["channel"]) or {}).get("deleted"):
                raise actions.OperatorError(f"that message was in #{m['channel']}, which is deleted")
            return {"message": stamped([dict(m)])[0]}
        if q.get("thread"):
            return {"messages": stamped(rec.thread(q["thread"]))}
        if q.get("channel"):
            # A deleted channel's history stays in the record, out of sight.
            gone = (rec.channels().get(q["channel"]) or {}).get("deleted")
            rows = [] if gone else rec.messages(channel=q["channel"])
        elif q.get("dm"):
            a, _, b = q["dm"].partition(",")
            b = b or "user"
            rows = rec.messages(dm=(a, b), include_plumbing="supervisor" in (a, b))
        else:
            rows = []
        shown = rows[-int(q.get("limit") or 500):]
        # A reply in the window whose thread began before it: bring the
        # first message too, or the page shows the reply as a post of its own.
        have = {r.get("id") for r in shown}
        missing = {r["thread"] for r in shown if r.get("thread") and r["thread"] not in have}
        if missing:
            shown = [r for r in rows[:len(rows) - len(shown)] if r.get("id") in missing] + shown
        return {"messages": stamped(shown), "reply_counts": rec.reply_counts()}

    # --- pictures, attachments, bookmarks ---------------------------------------

    def attach(self, team: str, body: dict) -> dict:
        import base64
        try:
            data = base64.b64decode(body.get("data") or "", validate=True)
        except ValueError:
            raise actions.OperatorError("send the file as base64") from None
        return actions.attach(self.team(team).dir, data, body.get("name") or "file",
                              by=self.author)

    def avatar(self, team: str, body: dict) -> dict:
        import base64
        t = self.team(team)
        if not body.get("data"):
            return actions.set_avatar(t.dir, body.get("who") or "", None)
        try:
            data = base64.b64decode(body["data"], validate=True)
        except ValueError:
            raise actions.OperatorError("send the picture as base64") from None
        return actions.set_avatar(t.dir, body.get("who") or "", data, body.get("ext") or ".png")

    def bookmarks(self, team: str, body: dict) -> dict:
        t = self.team(team)
        if body.get("task"):
            return {"task": actions.set_task_links(t.dir, body["task"], body.get("bookmarks") or [])}
        if body.get("channel"):
            return {"bookmarks": actions.set_channel_bookmarks(t.dir, body["channel"],
                                                                body.get("bookmarks") or [])}
        raise actions.OperatorError("say which channel or task")

    # --- changes ------------------------------------------------------------------

    def post(self, team: str, body: dict) -> dict:
        t = self.team(team)
        content = (body.get("content") or "").strip()
        kind = body.get("kind") or "work"
        if body.get("channel"):
            return actions.post(t.dir, body["channel"], content, author=self.author,
                                thread=body.get("thread") or None, kind=kind)
        if body.get("to"):
            return {"result": actions.dm(t.dir, body["to"], content, author=self.author,
                                         thread=body.get("thread") or None, kind=kind)}
        raise actions.OperatorError("say where: a channel or an agent")

    def message(self, team: str, body: dict) -> dict:
        """Edit or delete a message you sent (actions.edit_message). Someone
        with a link of their own changes only what they sent."""
        t, mid = self.team(team), body.get("id") or ""
        own = bool(self.person)
        if body.get("action") == "edit":
            return actions.edit_message(t.dir, mid, body.get("content") or "",
                                        by=self.author, own_only=own)
        if body.get("action") == "delete":
            return actions.delete_message(t.dir, mid, by=self.author, own_only=own)
        raise actions.OperatorError("edit or delete")

    def feedback(self, team: str, body: dict) -> dict:
        """Thumbs-down on an agent's message: the reason, and what it should
        have said, for the team's model of you (actions.record_feedback)."""
        return actions.record_feedback(self.team(team).dir, body.get("id") or "",
                                       body.get("correction") or "", body.get("reason") or "",
                                       by=self.author)

    def clear_waiting(self, team: str, body: dict) -> dict:
        return {"cleared": actions.clear_waiting(self.team(team).dir, ids=body.get("ids") or (),
                                                 sender=body.get("from"), by=self.author)}

    def channel(self, team: str, body: dict) -> dict:
        t = self.team(team)
        action = body.get("action")
        if action == "create":
            return actions.create_channel(t.dir, body.get("name", ""), body.get("members") or [],
                                          body.get("topic", ""),
                                          everyone=bool(body.get("everyone")))
        if action == "members":
            return {"members": actions.set_members(t.dir, body["name"], body.get("add") or [],
                                                   body.get("remove") or [],
                                                   everyone=body.get("everyone"))}
        if action == "wake":
            return {"wake": actions.set_channel_wake(t.dir, body["name"], body.get("agents") or [])}
        if action == "topic":
            actions.set_topic(t.dir, body["name"], body.get("topic") or "")
            return {"ok": True}
        if action == "group":
            return {"group": actions.set_channel_group(t.dir, body["name"], body.get("group") or "")}
        fn ={"archive": actions.archive_channel, "delete": actions.delete_channel,
              "restore": actions.restore_channel}.get(action)
        if fn:
            return fn(t.dir, body["name"])
        raise actions.OperatorError(f"unknown channel action {action!r}")

    def task_action(self, team: str, body: dict) -> dict:
        t = self.team(team)
        action = body.get("action")
        if self.person and action not in ("create", "update"):
            raise Forbidden(f"{action} is the operator's")
        if action == "create":
            return actions.create_task(
                t.dir, body.get("project") or "", body.get("title") or "",
                owner=body.get("owner") or None, note=body.get("note") or "",
                channel=body.get("channel") or None, status=body.get("status") or None,
                deadline=body.get("deadline") or None,
                requires_review=bool(body.get("requires_review")), rank=body.get("rank"),
                parent=body.get("parent") or None, level=body.get("level"),
                priority=body.get("priority"), auto_close=bool(body.get("auto_close")),
                thread=body.get("thread") or None, origin=body.get("origin") or None,
                every=body.get("every") or None)
        if action == "update":
            fields = ("status", "owner", "title", "project", "note", "channel", "deadline", "rank",
                      "parent", "level", "priority", "auto_close", "archived",
                      "blocked_by", "writes", "every")
            return actions.update_task(t.dir, body["id"],
                                       **{k: body[k] for k in fields if k in body})
        if action == "migrate_labels":
            return {"plan": actions.migrate_project_labels(t.dir, dry_run=bool(body.get("dry_run")))}
        if action == "waive":
            return actions.waive_review(t.dir, body["id"], by=self.author,
                                        reason=body.get("reason") or "waived on the board")
        raise actions.OperatorError(f"unknown task action {action!r}")

    def model(self, team: str, body: dict) -> dict:
        t = self.team(team)
        if not body.get("model"):
            return actions.clear_model(t.dir, body["agent"], by=self.author)
        return actions.set_model(t.dir, body["agent"], body["model"],
                                 until=body.get("until") or None,
                                 reason=body.get("reason") or "set from a-team", by=self.author)

    def setup(self) -> dict:
        """What a first run needs to know: this machine's runtimes, and where
        a new team would go."""
        return {"runtimes": starter.runtimes(), "teams_root": str(self.teams_root or "")}

    def new_team(self, body: dict) -> dict:
        """Create a team and start it. A team that made it but could not start
        is still made, and says why."""
        if not self.teams_root:
            raise actions.OperatorError("this app was started with --team-dir only; "
                                        "there is no teams root to add a team to")
        made = actions.create_team(self.teams_root, body.get("name") or "",
                                   body.get("runtime") or "")
        team = Team(Path(made["team_dir"]))
        try:
            started = team.start_supervisor()
        except Exception as e:
            started = {"started": False, "reason": str(e)}
        return {"team": team.name, "note": made["note"], "supervisor": started}

    def supervisor(self, team: str, body: dict) -> dict:
        t = self.team(team)
        if body.get("action") == "start":
            return t.start_supervisor()
        if body.get("action") == "stop":
            return t.stop_supervisor()
        if body.get("action") == "restart":
            return actions.restart(t.dir, now=bool(body.get("now")), by=self.author)
        raise actions.OperatorError("action is start, stop or restart")

    # --- admin --------------------------------------------------------------------

    def admin(self, team: str) -> dict:
        t = self.team(team)
        roster, rec = t.roster(), Record(t.dir)
        links = {n.lower() for n in people.names()}
        return {"agents": [{k: a.get(k) for k in ("name", *actions.AGENT_FIELDS) if k in a}
                           for a in roster.get("agents", [])],
                "fields": list(actions.AGENT_FIELDS),
                "memory_model": roster.get("memory_model"),
                "judge": actions.judge_model(t.dir),
                "pools": actions.model_pools(t.dir), "model_pools": roster.get("model_pools") or {},
                "avatars": actions.avatars(t.dir),
                "norms": actions.norms(t.dir),
                "quiet_mail": rec.quiet_mail() if hasattr(rec, "quiet_mail") else None,
                "operator": roster_lib.operator(roster), "operator_author": self.owner,
                "people": [{**p, "link": p["name"].lower() in links}
                           for p in roster_lib.people(roster)],
                "links": sorted(n for n in people.names()
                                if n.lower() not in roster_lib.aliases(roster))}

    def judge(self, team: str, body: dict) -> dict:
        """The model that judges memory recall and triggers; empty for the default."""
        return actions.set_judge_model(self.team(team).dir, body.get("model") or "")

    def pools(self, team: str, body: dict) -> dict:
        """The team's model pools, fallback order and priority work."""
        for k, kind in (("pools", dict), ("fallback_models", list), ("priority", dict)):
            if body.get(k) is not None and not isinstance(body[k], kind):
                raise actions.OperatorError(f"{k} is a JSON {'list' if kind is list else 'object'}")
        return actions.set_pools(self.team(team).dir, body.get("pools"), body.get("fallback_models"),
                                 body.get("priority"))

    def operator(self, team: str, body: dict) -> dict:
        """Who the team works for: the name shown on what you post, and
        the handles agents may @ you by."""
        return actions.set_operator(self.team(team).dir, body.get("name") or "",
                                    body.get("handles") or [])

    MAIL_LIMIT = 500

    def mail(self, team: str, since: str | None = None, limit=None) -> dict:
        """What reached whoever asks (Record.mail): to someone on a link of
        their own, what reached them as the roster person of that name; to
        the operator, what reached the user. Oldest first, after `since` (a
        message id), at most `limit`; `cursor` is the id to ask from next."""
        t = self.team(team)
        rec = Record(t.dir)
        who = "user"
        if self.person:
            doc = rec.roster()
            who = roster_lib.aliases(doc).get(self.person.lower())
            if who not in roster_lib.person_ids(doc):
                raise actions.OperatorError(f"{self.person} is not on {team}'s roster "
                                            f"people, so nothing is addressed to them")
        try:
            limit = max(1, min(int(limit or self.MAIL_LIMIT), self.MAIL_LIMIT))
        except (TypeError, ValueError):
            limit = self.MAIL_LIMIT
        rows = [r for r in rec.mail(who, since=since) if r.get("id")]
        more = len(rows) > limit
        rows = rows[:limit]
        return {"who": who, "messages": rows, "more": more,
                "cursor": rows[-1]["id"] if rows else since}

    def person_admin(self, team: str, body: dict) -> dict:
        """The roster's people, and their a-chat links. A link is the
        app's, not the team's: one person, one link, on every team here.
        A new link ends the old one, and the token is shown only now."""
        t, action, name = self.team(team), body.get("action"), body.get("name") or ""
        if action == "set":
            return actions.set_person(t.dir, name, handles=body.get("handles"),
                                      about=body.get("about"))
        if action == "remove":
            return actions.remove_person(t.dir, name)
        if action == "link":
            people.remove(name)
            try:
                return {"name": name, "token": people.add(name), "warning": people.WARNING}
            except people.PeopleError as e:
                raise actions.OperatorError(str(e)) from None
        if action == "unlink":
            if not people.remove(name):
                raise actions.OperatorError(f"{name} has no link")
            return {"unlinked": name}
        raise actions.OperatorError("action is set, remove, link or unlink")

    def agent(self, team: str, body: dict) -> dict:
        t = self.team(team)
        action, name = body.get("action"), body.get("name") or ""
        fields = {k: body[k] for k in actions.AGENT_FIELDS if k in body and k != "role"}
        if action == "add":
            return actions.add_agent(t.dir, name, role=body.get("role") or "",
                                     channels="all" if body.get("all_channels", True) else None,
                                     **fields)
        if action == "update":
            if "role" in body:
                fields["role"] = body["role"]
            return actions.update_agent(t.dir, name, **fields)
        if action == "remove":
            return actions.remove_agent(t.dir, name)
        raise actions.OperatorError("action is add, update or remove")

    def norms(self, team: str, body: dict) -> dict:
        return actions.set_norms(self.team(team).dir, body.get("text") or "", by=self.author)

    def memories(self, team: str, agent: str) -> dict:
        """One agent's memories with their history, its archive, its recent
        memory reviews, and how recall has gone for it."""
        t = self.team(team)
        rec = Record(t.dir)
        if agent not in rec.agents():
            raise actions.OperatorError(f"no teammate named {agent!r}")
        saved = {m["name"]: m for m in rec.memories(agent)}
        stats = rec.memory_stats(agent)
        for m in stats:
            mem = saved.get(m["name"], {})
            m["content"], m["why"] = mem.get("body", ""), mem.get("why", "")
            m["pinned"], m["kind"] = mem.get("pinned", False), mem.get("kind", "detail")
            m["triggers"] = mem.get("triggers", [])
        reviews = [e for e in rec.events("memory_review") if e.get("agent") == agent][-5:]
        queued = rec.memory_review_queued(agent)
        recall = rec.recall_stats(agent) if hasattr(rec, "recall_stats") else None
        return {"memories": stats, "archived": rec.memory_archive(agent),
                "reviews": list(reversed(reviews)), "review_queued": queued, "recall": recall}

    def memory(self, team: str, body: dict) -> dict:
        t = self.team(team)
        if body.get("action") == "restore":
            return actions.restore_memory(t.dir, body.get("agent") or "", body.get("id") or "",
                                          by=self.author)
        if body.get("action") == "review":
            return actions.review_memory(t.dir, body.get("agent") or "", by=self.author)
        if body.get("action") == "save":
            return actions.save_memory(t.dir, body.get("agent") or "", body.get("name") or "",
                                       body.get("content") or "", body.get("description") or "",
                                       by=self.author, pinned=body.get("pinned"),
                                       kind=body.get("kind"))
        if body.get("action") == "delete":
            return actions.delete_memory(t.dir, body.get("agent") or "", body.get("name") or "",
                                         by=self.author)
        raise actions.OperatorError("action is save, delete, restore or review")

    # --- update -------------------------------------------------------------------

    def versions(self) -> dict:
        from ateam import __version__
        teams = []
        for name, t in self.refresh().items():
            beat = Record(t.dir).supervisor() or {}
            teams.append({"name": name, "running": bool(beat), "version": beat.get("version"),
                          "restartable": bool(beat.get("restartable")),
                          "draining": bool(beat.get("draining")),
                          "inflight": beat.get("inflight") or [], "started": beat.get("started")})
        return {"version": __version__, "teams": teams,
                "update": {k: v for k, v in self.updating.items() if k != "log"},
                "log": self.updating.get("log", [])[-200:]}

    def update(self, team: str, body: dict) -> dict:
        from . import update as up
        if body.get("action") == "check":
            try:
                return up.plan()
            except Exception as e:
                return {"error": str(e)}
        if body.get("action") == "restart":
            # The installed code is newer than this process: an upgrade
            # landed under a running server, and the page, read from disk,
            # already calls what only the new code answers.
            threading.Timer(0.5, self.reexec).start()
            return {"restarting": True}
        if body.get("action") != "run":
            raise actions.OperatorError("action is check, run or restart")
        if self.updating.get("state") == "running":
            raise actions.OperatorError("an update is already running")
        self.updating = {"state": "running", "log": [],
                         "started": time.strftime("%Y-%m-%d %H:%M:%S")}
        threading.Thread(target=self._run_update, args=(bool(body.get("now")),),
                         daemon=True).start()
        return {"started": True}

    def _run_update(self, now: bool) -> None:
        from . import update as up
        log = self.updating["log"].append
        try:
            out = up.run([t.dir for t in self.refresh().values()], now=now, log=log)
        except Exception as e:
            out = {"error": f"{type(e).__name__}: {e}"}
        if out.get("error"):
            log(f"error: {out['error']}")
            self.updating.update(state="error", error=out["error"])
            return
        log("restarting a-team…")
        self.updating.update(state="restarting", result=out)
        time.sleep(1.5)                  # let the page see "restarting" first
        self.reexec()

    def restart_args(self) -> list[str]:
        """The page reloads itself, so a restart opens no second browser tab."""
        return [a for a in self.argv if a not in ("--open", "--no-open")] + ["--no-open"]

    def _reexec(self) -> None:
        """Replace this process with a fresh one on the new code: same
        arguments (less --open), same token, same port."""
        os.environ["ATEAM_TOKEN"] = self.token
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable, "-m", "ateam.chat", *self.restart_args()])


def _app_version() -> str:
    from . import __version__
    return __version__


_INSTALLED: dict = {}


def _installed_version() -> str | None:
    """The version on disk now, which an upgrade under a running server
    changes while _app_version() stays what this process started on."""
    init = Path(__file__).resolve().parent.parent / "__init__.py"
    try:
        mtime = init.stat().st_mtime
        if _INSTALLED.get("mtime") != mtime:
            m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', init.read_text(encoding="utf-8"), re.M)
            _INSTALLED.update(mtime=mtime, version=m.group(1) if m else None)
    except OSError:
        return None
    return _INSTALLED.get("version")


#: Kinds the page folds away as quiet updates; a thread reply of one of
#: these does not mark its channel.
QUIET_KINDS = {"ack", "fyi", "status"}


def _handles_re(handles: set[str]):
    """One pattern for an @ of any of `handles`, as channels reads an @."""
    alts = "|".join(sorted((re.escape(h) for h in handles), key=len, reverse=True))
    return re.compile(r"(?<![\w@])@(?:" + alts + r")(?![\w-]|\.\w)", re.I) if alts else None


def mentions_me(m: dict, handles: set[str], said=None, leading_only: bool = False) -> bool:
    """Whether a message mentions you: an @ of one of your handles in it,
    or recorded so when it was posted. The text is read too, because what
    was recorded depends on the code the agent posted with and the roster
    then. A handle inside code or a quoted line is not a mention
    (channels.prose), nor, with `leading_only`, one after the post's
    opening; a record made from one of those is not believed."""
    from ateam import channels
    said = said if said is not None else _handles_re(handles)
    text = m.get("content") or ""
    if said and said.search(channels.leading(text) if leading_only else channels.prose(text)):
        return True
    return "user" in (m.get("mentions") or []) and not (said and said.search(text))


#: Answers longer than this many bytes are compressed.
GZIP_OVER = 16_000


class Handler(BaseHTTPRequestHandler):
    app: App = None                  # set by serve()
    server_version = "a-team"

    def log_message(self, fmt, *args):  # quiet; errors still go to stderr
        pass

    # --- plumbing ------------------------------------------------------------------

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _raw(self, p: Path):
        """A file's bytes, for <img> and the like. A file here may have been
        written by an agent: the sandbox keeps an SVG opened in a tab from
        running script as you."""
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        try:
            data = p.read_bytes()
        except OSError:
            return self._json({"error": "unreadable"}, 404)
        return self._send(200, data, ctype, {"Content-Security-Policy": "sandbox; script-src 'none'",
                                             "Content-Disposition": "inline"})

    def _json(self, obj, status: int = 200):
        body, extra = json.dumps(obj, default=str).encode(), {}
        # The page is often on another machine, over a tunnel or a VPN, and
        # a large team's tasks are megabytes of text.
        if len(body) > GZIP_OVER and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body, extra = gzip.compress(body, 1), {"Content-Encoding": "gzip"}
        self._send(status, body, "application/json", extra)

    def _local(self) -> bool:
        """Is the Host header one this server answers to?

        The check stops DNS rebinding: a page on evil.example whose name is
        made to resolve here sends Host: evil.example. Loopback names always
        pass; so does the name given to --host, and each --allow-host: the
        name a proxy in front (tailscale serve, caddy) passes on. Bound
        beyond loopback, so does any IP literal, which no rebinding attack
        can produce.
        """
        raw = self.headers.get("Host") or ""
        host = raw[1:raw.index("]")] if raw.startswith("[") and "]" in raw \
            else raw.rsplit(":", 1)[0]
        host = host.lower()
        if host in ("127.0.0.1", "localhost", "::1") or host == self.app.host.lower() \
                or host in self.app.allow_hosts:
            return True
        # A leading dot allows every name under it (".tailnet.ts.net"). That
        # is wider than one name: anyone who can make a name under that
        # suffix resolve here can use the token in a page of theirs.
        if any(h.startswith(".") and (host.endswith(h) or host == h[1:])
               for h in self.app.allow_hosts):
            return True
        if is_loopback(self.app.host):
            return False
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return False

    def _is_operator(self, token: str) -> bool:
        # As bytes: compare_digest raises on a str that is not ASCII.
        return secrets.compare_digest(token.encode("utf-8", "replace"), self.app.token.encode())

    def _authed(self) -> bool:
        """Is this the operator, or someone with a link? Sets app.person, for
        this request's thread, to which; a thread may serve an earlier request."""
        self.app.person = None
        c = SimpleCookie(self.headers.get("Cookie") or "")
        given = [c[COOKIE].value] if COOKIE in c else []
        given.append(self.headers.get("X-Token", ""))
        if any(map(self._is_operator, given)):
            return True
        self.app.person = next(filter(None, map(people.who, given)), None)
        return self.app.person is not None

    def _query(self) -> tuple[str, dict]:
        u = urlparse(self.path)
        return u.path, {k: v[-1] for k, v in parse_qs(u.query).items()}

    # --- routes ----------------------------------------------------------------------

    def do_GET(self):
        if not self._local():
            return self._send(403, b"local only", "text/plain")
        path, q = self._query()
        if path in ("/", "/index.html", "/wiki", "/board", "/admin"):
            extra = {}
            if q.get("token") and (self._is_operator(q["token"]) or people.who(q["token"])):
                extra["Set-Cookie"] = f"{COOKIE}={q['token']}; Path=/; HttpOnly; SameSite=Strict"
            elif not self._authed():
                return self._send(401, b"Open the URL a-team printed (it carries the token).",
                                  "text/plain")
            page = {"/wiki": "wiki.html", "/board": "board.html",
                    "/admin": "admin.html"}.get(path, "index.html")
            return self._send(200, (STATIC / page).read_bytes(), "text/html; charset=utf-8", extra)
        if path == "/favicon.ico":          # what browsers ask for unprompted
            return self._send(200, (STATIC / "favicon.svg").read_bytes(), "image/svg+xml")
        if path.startswith("/static/"):
            f = (STATIC / path[len("/static/"):]).resolve()
            if STATIC not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            return self._send(200, f.read_bytes(), ctype)
        if not path.startswith("/api/"):
            return self._send(404, b"not found", "text/plain")
        if not self._authed():
            return self._json({"error": "not authorised"}, 401)
        if self.app.person and path not in PERSON_GET:
            return self._json({"error": "that is the operator's"}, 403)
        try:
            if path == "/api/setup":
                return self._json(self.app.setup())
            if path == "/api/teams":
                return self._json({"teams": self.app.teams()})
            team = q.get("team", "")
            if path == "/api/state":
                return self._json(self.app.state(team, quick=bool(q.get("quick"))))
            if path == "/api/messages":
                return self._json(self.app.messages(team, q))
            if path == "/api/artifact":
                return self._json(self.app.team(team).read_artifact(q.get("path", ""),
                                                                    not self.app.person))
            if path == "/api/tasks":
                return self._json({"tasks": self.app.tasks(team)})
            if path == "/api/task":
                return self._json(self.app.task(team, q.get("id", "")))
            if path == "/api/search":
                return self._json({"hits": Record(self.app.team(team).dir).search(q.get("q", ""))})
            if path == "/api/models":
                # The team's runner -- its roster's supervisor block, as
                # the supervisor Start launches would use -- not this app's
                # environment, which named no runner and listed nothing.
                return self._json(Record(self.app.team(team).dir).runtime_models())
            if path == "/api/activity":
                rows = Record(self.app.team(team).dir).activity(q.get("agent") or "")
                return self._json({"events": stamped(rows)})
            if path == "/api/wiki":
                return self._json(self.app.team(team).wiki())
            if path == "/api/events":
                return self._events(team)
            if path == "/api/file":
                p, why = self.app.team(team).resolve(q.get("path", ""), not self.app.person)
                if p is None or not p.is_file():
                    return self._json({"error": why or "no such file"}, 404)
                return self._raw(p)
            if path == "/api/avatar":
                t = self.app.team(team)
                f = actions.avatars(t.dir).get(q.get("who", ""))
                if not f:
                    return self._json({"error": "no picture"}, 404)
                return self._raw(t.dir / actions.AVATARS / f)
            if path == "/api/mail":
                return self._json(self.app.mail(team, q.get("since") or None,
                                                q.get("limit")))
            if path == "/api/admin":
                return self._json(self.app.admin(team))
            if path == "/api/memories":
                return self._json(self.app.memories(team, q.get("agent", "")))
            if path == "/api/norm_candidates":
                return self._json({"groups": Record(self.app.team(team).dir).norm_candidates()})
            if path == "/api/versions":
                return self._json(self.app.versions())
        except actions.OperatorError as e:
            return self._json({"error": str(e)}, 400)
        except LookupError as e:
            return self._json({"error": str(e)}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        return self._json({"error": "unknown endpoint"}, 404)

    def do_POST(self):
        if not self._local() or not self._authed():
            return self._json({"error": "not authorised"}, 401)
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json({"error": "send JSON"}, 415)
        path, q = self._query()
        if self.app.person and path not in PERSON_POST:
            return self._json({"error": "that is the operator's"}, 403)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            cap = UPLOAD_BYTES if path in UPLOAD_PATHS else 1_000_000
            if length > cap:
                return self._json({"error": f"too large (at most {cap // 1_000_000} MB)"}, 413)
            body = json.loads(self.rfile.read(length) or b"{}")
            team = body.get("team") or q.get("team", "")
            route = {"/api/post": self.app.post, "/api/channel": self.app.channel,
                     "/api/model": self.app.model, "/api/supervisor": self.app.supervisor,
                     "/api/task": self.app.task_action, "/api/agent": self.app.agent,
                     "/api/norms": self.app.norms, "/api/memory": self.app.memory,
                     "/api/update": self.app.update, "/api/attach": self.app.attach,
                     "/api/avatar": self.app.avatar, "/api/bookmarks": self.app.bookmarks,
                     "/api/clear_waiting": self.app.clear_waiting,
                     "/api/message": self.app.message, "/api/operator": self.app.operator,
                     "/api/person": self.app.person_admin,
                     "/api/judge": self.app.judge, "/api/pools": self.app.pools,
                     "/api/feedback": self.app.feedback}
            if path == "/api/new_team":
                return self._json(self.app.new_team(body))
            fn = route.get(path)
            if fn is None:
                return self._json({"error": "unknown endpoint"}, 404)
            return self._json(fn(team, body))
        except actions.OperatorError as e:
            return self._json({"error": str(e)}, 400)
        except Forbidden as e:
            return self._json({"error": str(e)}, 403)
        except LookupError as e:
            return self._json({"error": str(e)}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _events(self, team: str):
        """Server-sent events: each row appended to the record, as it lands."""
        t = self.app.team(team)
        # No tool calls: a page looks at the state again for each event, and
        # a working team records several a second.
        feed = Feed(t.dir, tool_calls=False)
        rec = Record(t.dir)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        last_beat = 0.0
        try:
            while True:
                items = feed.poll()
                for it in items:
                    if isinstance(it, dict) and isinstance(it.get("item"), dict):
                        stamped([it["item"]])
                        # As the record reads it: a reply to a reply is in
                        # the thread of the first message, as on a reload.
                        th = it["item"].get("thread")
                        if it.get("stream") == "bus" and th:
                            it["item"]["thread"] = rec.roots().get(th, th)
                    self.wfile.write(b"data: " + json.dumps(it, default=str).encode() + b"\n\n")
                now = time.monotonic()
                if now - last_beat > 15:
                    self.wfile.write(b": keepalive\n\n")
                    last_beat = now
                self.wfile.flush()
                time.sleep(0.7)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


def _stop(signum, frame):
    raise SystemExit(0)


def start_teams(app: App) -> list[str]:
    """Start every team except those stopped on purpose; what happened to each."""
    out = []
    for name, team in app.refresh().items():
        why = Record(team.dir).stopped()
        if why:
            out.append(f"{name} stays stopped: {why}")
            continue
        try:
            done = team.start_supervisor()
            out.append(f"{name} started" if done.get("started")
                       else f"{name}: {done.get('reason')}")
        except Exception as e:
            out.append(f"{name} did not start: {e}")
    return out


def opens_browser(asked, host: str) -> bool:
    """--open or --no-open, or else: is someone at this machine's own screen?"""
    if asked is not None:
        return asked
    return is_loopback(host) and sys.stdout.isatty() and not os.environ.get("SSH_CONNECTION")


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def token_path() -> Path:
    """Where a generated token goes when it is not printed: beside the
    people file, readable only by this user."""
    return people.path().with_name("token")


def write_token(token: str, path: Path | None = None) -> Path:
    p = Path(path) if path else token_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    os.replace(tmp, p)
    return p


def serve(app: App, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    Handler.app = app
    app.host = host
    class Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        # The default of 5 turns a burst away at the door: a page opening
        # asks for a dozen things at once, and two pages do it twice.
        request_queue_size = 128

    httpd = Server((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def _probe(host: str, port: int, token: str, timeout: float = 3) -> int | None:
    """The status an a-team server at host:port gives this token (200: it
    is ours), or None when nothing answers."""
    import http.client
    try:
        c = http.client.HTTPConnection(host, port, timeout=timeout)
        c.request("GET", "/api/teams", headers={"Host": f"127.0.0.1:{port}", "X-Token": token})
        r = c.getresponse()
        r.read()
        return r.status
    except OSError:
        return None


def _write_private(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


def ensure(argv: list[str]) -> int:
    """`a-team ensure`: the app running, once, whoever asks.

    Downstream started the server from scripts, and each start minted a new
    token, so a second start left two servers and a stale link (about 290
    lines of their adapter). This reuses the token in --token-file (made,
    mode 0600, if missing; replaced with --rotate-token), asks host:port with
    it, and starts a detached server only if nothing answers. Two calls start
    one server with one token. The URL, token and all, goes to --url-file
    (0600), and is printed with the token left out. --public-url-command
    prints the base URL a browser should use (a tailnet name, say). Anything
    else is passed to the server: --teams-root, --allow-host, --author ...
    Starting the supervisor is not its job: that is --start-teams, systemd,
    or the roster's supervisor.launch.
    """
    import secrets
    ap = argparse.ArgumentParser(prog="a-team ensure", description=ensure.__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token-file", default=None, help=f"default {token_path()}")
    ap.add_argument("--url-file", default=None, help="default beside the token file, named url")
    ap.add_argument("--rotate-token", action="store_true",
                    help="a new token; a server running on the old one is left alone, "
                         "so stop it first")
    ap.add_argument("--public-url-command", default=None,
                    help="a shell command printing the base URL to give out")
    ap.add_argument("--wait", type=float, default=30, help="seconds to wait for a start")
    a, rest = ap.parse_known_args(argv)
    token_file = Path(a.token_file).expanduser() if a.token_file else token_path()
    url_file = Path(a.url_file).expanduser() if a.url_file else token_file.with_name("url")
    token = ""
    if not a.rotate_token:
        try:
            token = token_file.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
    if not token:
        token = secrets.token_urlsafe(24)
        write_token(token, token_file)
    probe_host = "127.0.0.1" if a.host in ("0.0.0.0", "::", "") else a.host
    status = _probe(probe_host, a.port, token)
    if status not in (None, 200):
        sys.exit(f"a-team ensure: something on {probe_host}:{a.port} answered {status} to the "
                 f"token in {token_file}; it is another server or one started with another "
                 f"token. Stop it, or point --token-file at its token.")
    how = "already running"
    if status is None:
        log = token_file.with_name("app.log")
        env = {**os.environ, "ATEAM_TOKEN": token}
        env.pop("ATEAM_AGENT", None)
        with open(log, "ab") as out:
            proc = subprocess.Popen(
                [sys.executable, "-m", "ateam.chat", *rest, "--host", a.host,
                 "--port", str(a.port), "--no-open"],
                env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                start_new_session=True)
        deadline = time.monotonic() + a.wait
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                sys.exit(f"a-team ensure: the server exited ({proc.returncode}); see {log}")
            if _probe(probe_host, a.port, token, timeout=1) == 200:
                break
            time.sleep(0.3)
        else:
            sys.exit(f"a-team ensure: the server did not answer within {a.wait:g}s; see {log}")
        _write_private(token_file.with_name("app.pid"), f"{proc.pid}\n")
        how = f"started (pid {proc.pid}, log {log})"
    base = f"http://{'[' + probe_host + ']' if ':' in probe_host else probe_host}:{a.port}/"
    if a.public_url_command:
        r = subprocess.run(a.public_url_command, shell=True, capture_output=True, text=True,
                           timeout=30)
        public = (r.stdout or "").strip().splitlines()[:1]
        if r.returncode != 0 or not public:
            sys.exit(f"a-team ensure: --public-url-command printed no URL "
                     f"(exit {r.returncode}): {(r.stderr or '').strip()[:200]}")
        base = public[0].rstrip("/") + "/"
    _write_private(url_file, f"{base}?token={token}\n")
    print(f"a-team: {how}; open {base} with ?token= the contents of {token_file} "
          f"(the whole URL is in {url_file})", flush=True)
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["people"]:
        return people.main(args[1:])
    if args[:1] == ["ensure"]:
        return ensure(args[1:])
    ap = argparse.ArgumentParser(prog="a-team", description=__doc__.split("\n\n")[0])
    from . import __version__
    ap.add_argument("--version", action="version",
                    version=f"a-team {__version__}")
    ap.add_argument("--teams-root", default=os.environ.get("ATEAM_TEAMS_ROOT") or scope.default_teams_root())
    ap.add_argument("--team-dir", action="append", default=[],
                    help="a team directory to show (repeatable)")
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default 127.0.0.1). Anything "
                         "beyond loopback is plain HTTP: anyone who can reach "
                         "it and has the printed URL can post as you")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--allow-host", action="append", default=[
        h for h in os.environ.get("ATEAM_ALLOW_HOSTS", "").replace(",", " ").split() if h],
                    help="a host name a proxy in front reaches this by, like "
                         "box.tailnet.ts.net for tailscale serve (repeatable; "
                         "or ATEAM_ALLOW_HOSTS, comma-separated). Other names "
                         "are refused, so a page elsewhere cannot use your token")
    ap.add_argument("--open", action=argparse.BooleanOptionalAction, default=None,
                    help="open the URL in a browser (default: yes when you start "
                         "it yourself on this machine, not over SSH or as a service)")
    ap.add_argument("--start-teams", action="store_true",
                    help="start each team that was not stopped on purpose, for "
                         "when this is what comes up after a restart")
    ap.add_argument("--author", default=os.environ.get("USER") or "operator",
                    help="your name on what you post")
    a = ap.parse_args(argv)
    if os.environ.get("ATEAM_AGENT"):
        sys.exit("a-team speaks as the operator; it will not run inside an agent's session")
    app = App(Path(a.teams_root).expanduser(), [Path(p) for p in a.team_dir], a.author)
    app.argv = list(argv if argv is not None else sys.argv[1:])
    app.allow_hosts = {h.lower().rstrip(".") for h in a.allow_host}
    httpd = serve(app, a.host, a.port)
    names = ", ".join(app.refresh()) or "none found"
    shown = "127.0.0.1" if a.host in ("0.0.0.0", "::", "") else a.host
    base = f"http://{'[' + shown + ']' if ':' in shown else shown}:{httpd.server_address[1]}/"
    url = f"{base}?token={app.token}"
    # A service's output goes to a log others can read, so the token is
    # printed only on a first run by hand, where the link is the way in.
    if app.token_given:
        where = "the ATEAM_TOKEN it was started with"
    elif a.open is False:
        try:
            where = f"the contents of {write_token(app.token)} (only this user can read it)"
        except OSError as e:
            sys.exit(f"a-team: could not write the token to {token_path()}: {e}; "
                     f"set ATEAM_TOKEN to choose one")
    else:
        where = None
    # As PID 1 in a container, Python ignores SIGTERM unless told otherwise.
    # Before the URL is printed: whoever waits for that may stop it next.
    signal.signal(signal.SIGTERM, _stop)
    print(f"a-team: {len(app.refresh())} team(s) ({names})\n"
          f"open  {url if where is None else f'{base} with ?token= {where}'}", flush=True)
    if not is_loopback(a.host):
        print(f"a-team: listening on {a.host}, beyond this machine, over plain "
              f"HTTP. Anyone who can reach it and has that URL can post as "
              f"{a.author} to agents with shells.", file=sys.stderr, flush=True)
    threading.Thread(target=app.warm, daemon=True).start()
    if a.start_teams:
        for line in start_teams(app):
            print(f"a-team: {line}", flush=True)
    if opens_browser(a.open, a.host):
        import webbrowser
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
