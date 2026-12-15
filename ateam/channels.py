"""Channels: shared rooms of agents (and the user) inside one team.

A channel has members. A post to it is logged once and copied to each
member's inbox. Posting does not wake anyone by itself: a member's copy is
quiet unless the post mentions them,

    @coder   that agent
    @here    every agent in the channel
    @all     every agent on the roster, members or not

and a quiet copy waits in the inbox until something else wakes its reader --
then it is read with everything else unread. So a busy channel costs no
turns, and a woken agent still sees what was said in its channels while it
was away.

A channel can also name members that every post wakes, mention or not
(its "wake" list): an agent that owns a channel's work -- docs in #docs --
picks up whatever is posted there. A post never wakes its own author, and
quiet kinds (fyi, status, ack) wake nobody.

A thread is the id of the message it hangs off; replies carry it.

Membership lives in <team_dir>/channels.json. A team with no channels file
has one implicit channel, "general", with every roster agent in it.

The user is not a member: the user reads every channel from the record
(bus.jsonl), and is never woken. @user, or an @handle of the operator's
(roster `operator`), is recorded in the post's `mentions` as "user", so a
client can show it as a mention; it wakes nobody.

A channel can be archived -- read-only, out of every agent's list, kept --
and restored. Deleting one is archiving it and hiding its history from
clients: its messages stay in bus.jsonl, which is the team's record, and a
deleted name cannot be reused until it is restored.
"""
import inspect
import json
import os
import re
import tempfile
import time
from pathlib import Path

from . import filelock
from . import roster as roster_lib
from .transport import wakes

FILE = "channels.json"
DEFAULT = "general"
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_MENTION = re.compile(r"(?<![\w@])@([A-Za-z0-9](?:[\w-]|\.(?=\w))*)")
# A fenced block (to its end, or the message's if it never closes) and an
# inline span on one line.
_CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`", re.S)
_QUOTED = re.compile(r"^[ \t]*>.*$", re.M)
_LEADING = re.compile(r"@[A-Za-z0-9](?:[\w-]|\.(?=\w))*[,:;.!?]*")


class ChannelError(ValueError):
    pass


def path(team_dir) -> Path:
    return Path(team_dir) / FILE


def _roster_doc(team_dir) -> dict:
    try:
        doc = json.loads((Path(team_dir) / "roster.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _roster_agents(team_dir) -> list[str]:
    doc = _roster_doc(team_dir)
    return [a["name"] for a in doc.get("agents", []) if isinstance(a, dict) and a.get("name")]


def closed(chan: dict) -> str | None:
    """"deleted" or "archived" if the channel is either, else None."""
    return "deleted" if chan.get("deleted") else "archived" if chan.get("archived") else None


def active(team_dir) -> dict[str, dict]:
    """The channels agents can see and post to: not archived, not deleted."""
    return {n: c for n, c in load(team_dir).items() if not closed(c)}


def load(team_dir) -> dict[str, dict]:
    """{name: {"members": [...], "topic": str, "created": ts}}.

    A channel with "everyone": true has the whole roster as members, kept
    up to date: an agent added later is in it without anyone ticking a box.
    """
    try:
        doc = json.loads(path(team_dir).read_text(encoding="utf-8"))
        chans = doc.get("channels", {}) if isinstance(doc, dict) else {}
        if isinstance(chans, dict) and chans:
            if any(c.get("everyone") for c in chans.values() if isinstance(c, dict)):
                roster = _roster_agents(team_dir)
                for c in chans.values():
                    if isinstance(c, dict) and c.get("everyone"):
                        c["members"] = sorted(roster)
            return chans
    except (OSError, ValueError):
        pass
    return {DEFAULT: {"members": _roster_agents(team_dir), "topic": "everyone",
                      "created": None, "implicit": True}}


def _save(team_dir, chans: dict) -> None:
    p = path(team_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps({"channels": chans}, indent=2) + "\n")
    os.replace(tmp, p)


def _edit(team_dir, fn):
    with filelock.locked(path(team_dir)):
        chans = {k: v for k, v in load(team_dir).items()}
        for v in chans.values():
            # The implicit #general is everyone; written down, it stays so.
            if v.pop("implicit", None):
                v["everyone"] = True
        out = fn(chans)
        _save(team_dir, chans)
        return out


def create(team_dir, name: str, members: list[str] | None = None, topic: str = "",
           everyone: bool = False) -> dict:
    name = (name or "").strip().lstrip("#").lower()
    if not _NAME.match(name):
        raise ChannelError("a channel name is lowercase letters, digits, - and _, "
                           "at most 40, e.g. 'billing' or 'sim-runs'")
    roster = set(_roster_agents(team_dir))
    unknown = sorted(set(members or []) - roster)
    if unknown:
        raise ChannelError(f"not on the roster: {', '.join(unknown)}")

    def do(chans):
        if name in chans:
            state = closed(chans[name])
            raise ChannelError(f"#{name} already exists" + (
                f" ({state}; restore it, or pick another name)" if state else ""))
        chans[name] = {"members": sorted(roster if everyone else set(members or [])),
                       "topic": topic.strip(),
                       "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        if everyone:
            chans[name]["everyone"] = True
        return chans[name]
    return _edit(team_dir, do)


def set_members(team_dir, name: str, add=(), remove=(),
                everyone: bool | None = None) -> list[str]:
    """Add and remove members. Removing anyone from an "everyone" channel
    makes its list explicit; everyone=True makes it follow the roster."""
    roster = set(_roster_agents(team_dir))
    unknown = sorted(set(add) - roster)
    if unknown:
        raise ChannelError(f"not on the roster: {', '.join(unknown)}")

    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        if everyone:
            chans[name]["everyone"] = True
            chans[name]["members"] = sorted(roster)
            return chans[name]["members"]
        if remove or everyone is False:
            chans[name].pop("everyone", None)
        members = (set(chans[name].get("members", [])) | set(add)) - set(remove)
        chans[name]["members"] = sorted(members)
        wake = set(chans[name].pop("wake", None) or ()) & members
        if wake:                            # only members are woken by every post
            chans[name]["wake"] = sorted(wake)
        return chans[name]["members"]
    return _edit(team_dir, do)


def set_wake(team_dir, name: str, agents) -> list[str]:
    """Which members every post to the channel wakes, mention or not."""
    agents = sorted(set(agents or ()))

    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        outside = [a for a in agents if a not in chans[name].get("members", [])]
        if outside:
            raise ChannelError(f"not in #{name}: {', '.join(outside)}; add them first")
        if agents:
            chans[name]["wake"] = agents
        else:
            chans[name].pop("wake", None)
        return agents
    return _edit(team_dir, do)


#: How often each kind of digest comes.
DIGEST_PERIODS = {"daily": 24 * 3600, "weekly": 7 * 24 * 3600}


def set_digest(team_dir, name: str, member: str, period: str | None) -> dict:
    """Give `member` one digest of the channel per period ("daily" or
    "weekly") instead of a copy of every post; None for every post again.
    An @mention still reaches them at once (downstream ask #32)."""
    if period is not None and period not in DIGEST_PERIODS:
        raise ChannelError(f"a digest is {' or '.join(DIGEST_PERIODS)}, or none")

    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        if member not in chans[name].get("members", []):
            raise ChannelError(f"{member} is not in #{name}")
        d = dict(chans[name].get("digest") or {})
        if period:
            d[member] = period
        else:
            d.pop(member, None)
        if d:
            chans[name]["digest"] = d
        else:
            chans[name].pop("digest", None)
        return d
    return _edit(team_dir, do)


def digest_text(team_dir, name: str, member: str, since: str) -> str | None:
    """The digest of #name since `since` for `member`: each thread with new
    posts, with how many and its first line, and the posts that mention
    them (already delivered). None when nothing happened. Built from the
    record, with no model call."""
    from .record import Record
    rows = [r for r in Record(team_dir).bus()
            if r.get("channel") == name and str(r.get("ts") or "") > since and r.get("from") != member]
    if not rows:
        return None
    threads: dict[str, list] = {}
    for r in rows:
        threads.setdefault(r.get("thread") or r.get("id"), []).append(r)
    by_id = {r.get("id"): r for r in Record(team_dir).bus() if r.get("channel") == name}
    lines = [f"Digest of #{name} since {since}: {len(rows)} post{'s' * (len(rows) != 1)} "
             f"in {len(threads)} thread{'s' * (len(threads) != 1)}."]
    for root, posts in sorted(threads.items(), key=lambda kv: kv[1][-1].get("ts") or ""):
        first = (by_id.get(root) or posts[0])
        head = " ".join(str(first.get("content") or "").split())[:140]
        who = sorted({str(p.get("from")) for p in posts})
        lines.append(f"- [thread {root}] {len(posts)} new, from {', '.join(who)}: {head}")
    mine = [r for r in rows if member in (r.get("mentions") or [])]
    if mine:
        lines.append(f"Mentioning you ({len(mine)}, already delivered): "
                     + ", ".join(str(r.get("id")) for r in mine[:20]))
    lines.append("Read a thread with check_inbox's ids, or ask in it.")
    return "\n".join(lines)


def set_topic(team_dir, name: str, topic: str) -> None:
    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        chans[name]["topic"] = topic.strip()
    _edit(team_dir, do)


def archive(team_dir, name: str, by: str = "user") -> dict:
    """Read-only and out of every list; reversible with restore()."""
    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        chans[name]["archived"] = time.strftime("%Y-%m-%d %H:%M:%S")
        chans[name]["archived_by"] = by
        return chans[name]
    return _edit(team_dir, do)


def delete(team_dir, name: str, by: str = "user") -> dict:
    """Archive, and hide the history from clients. The messages stay in
    bus.jsonl: that is the team's record, and reviews and reports read it."""
    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        chans[name].setdefault("archived", now)
        chans[name]["deleted"] = now
        chans[name]["deleted_by"] = by
        return chans[name]
    return _edit(team_dir, do)


def set_group(team_dir, name: str, group: str) -> str:
    """File a channel under a group, for the people reading the sidebar;
    "" takes it out of any. Agents do not see groups."""
    group = " ".join(str(group or "").split())
    if len(group) > 40:
        raise ChannelError("a group name is at most 40 characters")

    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        if group:
            chans[name]["group"] = group
        else:
            chans[name].pop("group", None)
        return group
    return _edit(team_dir, do)


def set_bookmarks(team_dir, name: str, bookmarks: list) -> list[dict]:
    """Replace a channel's bookmarks: [{title, url}], kept in channels.json."""
    from .tasks import _links
    marks = _links(bookmarks)

    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        if marks:
            chans[name]["bookmarks"] = marks
        else:
            chans[name].pop("bookmarks", None)
        return marks
    return _edit(team_dir, do)


def restore(team_dir, name: str) -> dict:
    def do(chans):
        if name not in chans:
            raise ChannelError(f"no channel #{name}")
        for k in ("archived", "archived_by", "deleted", "deleted_by"):
            chans[name].pop(k, None)
        return chans[name]
    return _edit(team_dir, do)


def members(team_dir, name: str) -> list[str]:
    chans = load(team_dir)
    if name not in chans or chans[name].get("deleted"):
        live = active(team_dir)
        raise ChannelError(f"no channel #{name}; channels: "
                           f"{', '.join('#' + c for c in sorted(live)) or 'none'}")
    if chans[name].get("archived"):
        raise ChannelError(f"#{name} is archived and takes no posts; ask the "
                           f"operator to restore it if it is still needed")
    return list(chans[name].get("members", []))


def of(team_dir, agent: str) -> list[str]:
    """The open channels `agent` is a member of."""
    return sorted(n for n, c in active(team_dir).items() if agent in c.get("members", []))


def prose(content: str) -> str:
    """`content` without its code or quoted lines: what is in backticks is
    written about, not said, and a line quoted with ">" is someone else's
    words. A note on how mentions work, a pasted log, or a draft reply quoted
    for review names handles without calling anyone."""
    return _QUOTED.sub(" ", _CODE.sub(" ", content or ""))


def leading(content: str) -> str:
    """The @handles a post opens with, before its first other word: who it
    is addressed to, as opposed to whom it talks about."""
    out = []
    for word in prose(content).split():
        if not _LEADING.fullmatch(word):
            break
        out.append(word)
    return " ".join(out)


def operator_leading_only(doc: dict) -> bool:
    """The roster's "operator_mention_position": "leading_only": an operator
    handle is a mention only where the post opens with it."""
    return isinstance(doc, dict) and doc.get("operator_mention_position") == "leading_only"


def handles_in(content: str) -> list[str]:
    """Each @handle in `content`, as written; none from inside code."""
    return _MENTION.findall(prose(content))


def mentioned(content: str, channel_members: list[str], roster: list[str],
              aliases: dict[str, str] | None = None, operator_leading_only: bool = False) -> set[str]:
    """Who a post mentions: named agents on the roster, @here, @all, and
    "user" for @user or an operator handle. A name may drop the team prefix or its
    case (@Ada wakes at-Ada) when that leaves exactly one agent it can mean,
    or be an agent's alias. "user" is never woken; the caller sees to that.
    With `operator_leading_only`, the operator is mentioned only by a handle
    the post opens with (leading())."""
    out: set[str] = set()
    known = set(roster)
    opening = set(_MENTION.findall(leading(content))) if operator_leading_only else None
    for name in handles_in(content):
        low = name.lower()
        if low == "here":
            out |= set(channel_members)
        elif low in ("all", "everyone", "channel"):
            out |= known
        else:
            who = "user" if low == "user" else roster_lib.resolve_name(name, roster, aliases)
            if who == "user" and opening is not None and name not in opening:
                continue                      # talked about, not to
            if who:
                out.add(who)
    return out


def operator_named_mid_text(content: str, doc: dict) -> list[str]:
    """Operator handles a post names after its opening, outside code and
    quotes: the ones "operator_mention_refuse" refuses."""
    opening = set(_MENTION.findall(leading(content)))
    aliases = roster_lib.aliases(doc)
    return [h for h in handles_in(content) if h not in opening
            and (h.lower() == "user" or aliases.get(h.lower()) == "user")]


def post(transport, team_dir, channel: str, content: str, kind: str = "work",
         thread: str | None = None, task_id: str | None = None,
         author: str | None = None, predicted: str | None = None) -> dict:
    """Post as `transport.me`. Returns {"id", "channel", "woke": [...]}.

    An agent may post only to a channel it belongs to; the user and the
    roster's people may post anywhere. @all reaches roster agents outside the channel too: they get a
    copy, which wakes them.
    """
    chan = (channel or "").strip().lstrip("#")
    who = transport.me
    chan_members = members(team_dir, chan)
    doc = _roster_doc(team_dir)
    persons = roster_lib.person_ids(doc)
    if who != "user" and who not in persons and who not in chan_members:
        raise ChannelError(f"{who} is not in #{chan}; members: "
                           f"{', '.join(chan_members) or 'nobody'}")
    if thread:
        _check_thread(team_dir, chan, thread)
    roster = _roster_agents(team_dir)
    named = mentioned(content, chan_members, roster, roster_lib.aliases(doc),
                      operator_leading_only(doc)) - {who}
    listening = (set(load(team_dir).get(chan, {}).get("wake") or ()) & set(chan_members)) - {who}
    woke = (named - {"user"} - persons) | listening     # a person is shown it, never woken
    # A member on a digest gets this post in the digest, unless it is
    # addressed to them (ask #32).
    digesting = set((load(team_dir).get(chan, {}).get("digest") or {})) - woke
    recipients = sorted((set(chan_members) | woke) - {who, "user"} - persons - digesting)
    params = inspect.signature(transport.post).parameters
    extra = {"predicted": predicted} if predicted and any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()) else {}
    if "wake" in params:
        post_id = transport.post(chan, recipients, content, kind=kind, mentioned=named,
                                 task_id=task_id, thread=thread, author=author,
                                 wake=listening, **extra)
    else:                       # a transport from before the wake list
        post_id = transport.post(chan, recipients, content, kind=kind,
                                 mentioned=named | listening,
                                 task_id=task_id, thread=thread, author=author)
    if not wakes(kind):
        woke = set()
    return {"id": post_id, "channel": chan, "woke": sorted(woke),
            "delivered_to": recipients, "mentions_user": "user" in named}


def _check_thread(team_dir, chan: str, thread: str) -> None:
    """Refuse a reply under a message that is not in this channel.

    An agent passed the id of the operator's direct message as the thread of
    a post in #top-of-the-morning; about 25 replies copied it, and every one
    showed up loose in the channel, under a thread no channel has. The id
    named may be any message in the channel -- a reply too, so the chains
    replied to replies before replies were filed under the first message
    keep working."""
    from . import logtail
    row = next((r for r in logtail.newest(Path(team_dir) / "bus.jsonl",
                                          contains=str(thread).encode())
                if r.get("id") == thread), None)
    if row is None:
        raise ChannelError(f"no message has the id {thread!r}: pass the [id ...] of a post "
                           f"in #{chan} to reply in its thread, or leave thread out")
    if row.get("channel") != chan:
        where = f"#{row['channel']}" if row.get("channel") else "a direct message"
        raise ChannelError(f"message {thread} is in {where}, not #{chan}: a thread here "
                           f"answers a post in #{chan}; to answer that message, reply "
                           f"where it was sent, or leave thread out to post here")


def notice(team_dir, channel: str, who: str, content: str,
           task_id: str | None = None, thread: str | None = None) -> str | None:
    """A quiet line in a channel about something done elsewhere -- a task
    linked to it changed. Logged as `who`, copied to members as "status",
    so it wakes nobody; skipped for a closed channel. Never raises: a note
    about a change must not undo the change."""
    try:
        c = load(team_dir).get(channel)
        if not c or closed(c):
            return None
        from .transport import load as load_transport
        from .transport_file import FileTransport
        t = (load_transport(who) if os.environ.get("ATEAM_BUS_TRANSPORT")
             else FileTransport(who, {"team_dir": str(team_dir)}))
        try:
            return t.post(channel, [m for m in c.get("members", []) if m != who],
                          content, kind="status", task_id=task_id, thread=thread)
        finally:
            if hasattr(t, "close"):
                t.close()
    except Exception:
        return None
