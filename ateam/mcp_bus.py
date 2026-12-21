"""MCP stdio server giving one agent peer-to-peer (A2A) messaging.

Antigravity exposes no native peer messaging publicly — Teamwork coordinates
through workspace artifacts, and the SDK offers only subagents. This server
supplies the channel, and because it is MCP it works identically in the agy CLI
(plugin mcp_config.json), the desktop hub, and SDK agents.

The wire is pluggable (see ateam/transport.py): the default file bus works
anywhere agents share a filesystem, and ATEAM_BUS_TRANSPORT swaps in a native
implementation without changing the agent-facing tools.

Delivery is inbox-based rather than push: when the harness owns the agent loop
nobody can force a peer to take a turn, so peers leave mail and agents read it.
The teammate/worker distinction stays structural — teammates are *messaged*
through this server; workers are *spawned* by the harness and never appear here.

Identity: `python -m ateam.mcp_bus <team_dir> <agent_name>` (SDK path), or
omit the arguments and set ATEAM_AGENT (agy CLI path, where mcp_config.json is
static and the session supplies identity). Refuses to start nameless rather than
guessing, so messages can never be filed under the wrong agent.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import mcp_base
from .mcp_base import fit, serve, string, tool
from . import heartbeat, policy, steer
from . import roster as roster_lib
from .transport import KINDS, Transport, load

# The repo this module lives in, for resolving relative proof paths and the
# project venv without baking any one machine's layout into the file.
_REPO_ROOT = Path(__file__).resolve().parent.parent

TOOLS = [
    tool("send_to_teammate",
         "Send a message to a persistent teammate (a peer agent with its own "
         "memory and role) or to 'user'. Delivery is asynchronous: it lands in "
         "their inbox and they act on it when they next check. Include full "
         "context and a concrete ask — they cannot see your conversation.",
         {"to": string("Teammate name from list_teammates, or 'user'"),
          "content": string("The message: context, the ask, where to put results. "
                            "msg:<id> links to a message"),
          "kind": {"type": "string", "enum": list(KINDS),
                   "description": "What this message is. deliverable, question, "
                                  "blocker, review and reminder wake the recipient "
                                  "(as does the default, work); ack, fyi and status "
                                  "are left in their inbox for their next wake and "
                                  "wake nobody -- use them for anything that needs "
                                  "no action"},
          "task_id": string("The task this is about, if any"),
          "thread": string("To reply in a thread: the id of any message in it "
                           "(shown as [id ...] on every message you receive); the "
                           "reply goes under the thread's first message"),
          "predicted": string("When this goes to the operator: one line on how you expect "
                              "them to react (\"approves, asks what it costs\"). It is kept "
                              "with the message, not shown to them, and compared with what "
                              "they say -- how you learn how they think")},
         ["to", "content"]),
    tool("post_to_channel",
         "Post to a channel you are a member of. Everyone in it can read it; it "
         "wakes only the agents it mentions (@name, @here for the channel, @all "
         "for the whole team) -- everyone else reads it the next time they are "
         "woken for anything. Reply in a thread by passing the id of the message "
         "you are answering.",
         {"channel": string("Channel name, e.g. 'billing' (see list_channels)"),
          "content": string("The post. Mention who must act: @coder, @here. "
                            "msg:<id> links to a message"),
          "kind": {"type": "string", "enum": list(KINDS),
                   "description": "What this post is; same kinds as send_to_teammate"},
          "thread": string("Id of any message in the thread this replies in, if any; "
                           "the reply goes under the thread's first message"),
          "task_id": string("The task this is about, if any. With no thread, the post "
                            "goes in the task's thread"),
          "predicted": string("When this goes to the operator: one line on how you expect "
                              "them to react (\"approves, asks what it costs\"). It is kept "
                              "with the message, not shown to them, and compared with what "
                              "they say -- how you learn how they think")},
         ["channel", "content"]),
    tool("list_channels",
         "List the channels you are in, with their members and topics, and "
         "who every post there wakes without a mention.", {}),
    tool("broadcast",
         "Send one message to every teammate at once. Use sparingly — for "
         "announcements, not for delegating work (delegate by name instead).",
         {"content": string("The announcement")}, ["content"]),
    tool("check_inbox",
         "Read and clear messages other agents have sent you, oldest first. "
         "Check at the start of a task and again before reporting a task "
         "finished — a teammate may have answered your question while you "
         "were working. If it says more are unread, call it again. With a "
         "deep inbox, summary=true shows what is for you (direct messages, "
         "posts that mention you, blockers) and counts the rest by channel; "
         "ack_channel / ack_older_than then mark channel posts that did not "
         "mention you read without showing them.",
         {"summary": {"type": "boolean",
                      "description": "Show direct messages, posts that mention you and "
                                     "blockers; count the other channel posts by channel "
                                     "and kind and leave them unread"},
          "ack_channel": string("Mark this channel's unread posts that did not mention "
                                "you read, unseen; '*' for every channel"),
          "ack_older_than": string("Mark unread channel posts that did not mention you, "
                                   "from before this time ('2026-12-11 09:00:00' or "
                                   "'2026-12-11'), read, unseen")}),
    tool("list_teammates",
         "List your teammates (persistent peers you can message), their "
         "roles, and how busy each is, you included: working now or not, "
         "mail waiting, and the share of the last hour and day spent in "
         "turns. Use it to spread the work. If you are among the busiest and "
         "part of your work fits a less busy teammate's role, hand that part "
         "to them. If you are among the least busy, offer the busiest your "
         "help. Workers you spawn yourself are not teammates and are not "
         "listed here.", {}),
    tool("record_review",
         "Record a verification review of a feature, change, or task. "
         "Must specify what was reviewed, who authored the work, verdict "
         "('approved' or 'changes_requested'), and findings, plus the evidence: "
         "for code, proof_file (a test file with executable assertions); for a "
         "document, deliverable and criteria (each requirement matched to a "
         "quoted passage). You cannot review your own work.",
         {"what": string("What was reviewed (feature, branch, PR, or task)"),
          "author": string("Agent whose work this review verifies (not you)"),
          "verdict": string("Verdict: 'approved' or 'changes_requested'"),
          "proof_file": string("Path to a test file containing executable assertions"),
          "findings": string("Observations, defect analysis, or behavior notes"),
          "finding_list": {"type": "array", "description":
                           "The defects found, one entry each, so the author can answer "
                           "each one (answer_finding) and the team can count them: "
                           "{id, text, axis, severity, round}. id defaults to F1, F2...; "
                           "axis is what kind of defect (e.g. correctness, comms, "
                           "scope); round is which review of this work it is (default: "
                           "counted from the earlier reviews of the same task)",
                           "items": {"type": "object"}},
          "task_id": string("The task this review verifies, if it has one; a task "
                            "that requires_review closes only on an approved "
                            "review naming it"),
          "deliverable": string("For a document (report, plan, doc) instead of code: "
                                "its path. Pass criteria with it; proof_file is then "
                                "not needed"),
          "criteria": {"type": "array", "description":
                       "For a document: one entry per thing the work was asked to "
                       "do -- {requirement, quote} with a sentence copied verbatim "
                       "from the deliverable that meets it, or {requirement, met: "
                       "false, why}. Every quote is checked against the file.",
                       "items": {"type": "object"}}},
         ["what", "author", "verdict"]),
    tool("answer_finding",
         "Answer one finding of a review of your work: why it happened, and "
         "what you changed (or why you changed nothing). The answer is kept "
         "with the review and shown by list_reviews.",
         {"task_id": string("The task the review names"),
          "finding_id": string("The finding's id, as list_reviews shows it (F1, F2...)"),
          "why": string("Why it happened"),
          "change": string("What you changed, or why nothing")},
         ["task_id", "finding_id", "why"]),
    tool("mark_prediction",
         "Mark a teammate's prediction of how the operator would react: hit "
         "if it got the substance of their reaction right, miss if not, and "
         "why. You cannot mark your own.",
         {"msg_id": string("The id of the message the prediction was made with"),
          "verdict": {"type": "string", "enum": ["hit", "miss"]},
          "why": string("One sentence: what they actually cared about")},
         ["msg_id", "verdict"]),
    tool("list_reviews",
         "List durable verification reviews recorded for this team, newest "
         "first. A long history is cut short with a count of what was left "
         "out; pass task_id to see one task's reviews.",
         {"task_id": string("Only the reviews naming this task")}),
    tool("record_retro",
         "Record your answers to the three retrospective questions. Call this "
         "when asked to reflect, instead of (or as well as) writing the "
         "answers in your reply — the retrospective reads this record "
         "directly, and on some hosts your reply text never reaches it. "
         "Each answer must be a real sentence grounded in the work record; "
         "stubs like 'none' or 'n/a' are rejected.",
         {"went_well": string("What went well, grounded in the record"),
          "did_not": string("What did not go well, or cost more than it should"),
          "should_change": string(
              "One concrete change — a rule a gate could check, or an "
              "explicit 'no change, and here is why'")},
         ["went_well", "did_not", "should_change"]),
    tool("list_retros",
         "The team's retrospectives: the latest report's outcome and each "
         "teammate's most recent recorded answers. record_retro writes these; "
         "this reads them back.",
         {}),
]

# Roster mutation is off unless ATEAM_ROSTER_ADMIN=1 *and* the transport
# supports it. Team composition is the operator's call, not something an agent
# should do to itself mid-task.
ADMIN_TOOLS = [
    tool("roster_add",
         "Add a teammate to the roster. Takes effect for sessions started "
         "afterwards; existing sessions learn of them on their next start.",
         {"name": string("Short agent name, e.g. 'qa'"),
          "role": string("One-line description of what this agent owns")},
         ["name", "role"]),
    tool("roster_remove", "Remove a teammate from the roster.",
         {"name": string("Agent name to remove")}, ["name"]),
    tool("grant_workspace",
         "Grant a workspace directory path to the team or a specific agent.",
         {"workspace": string("Path to workspace directory"),
          "agent": string("Optional agent name. If omitted, granted to the whole team")},
         ["workspace"]),
    tool("revoke_workspace",
         "Revoke a workspace directory path from the team or a specific agent.",
         {"workspace": string("Path to workspace directory"),
          "agent": string("Optional agent name. If omitted, revoked from the whole team")},
         ["workspace"]),
    tool("stop_team",
         "Stop the running team by writing the .stop sentinel.",
         {"reason": string("Optional reason for stopping the team")}),
    tool("start_team",
         "Resume team execution by removing the .stop sentinel.",
         {}),
    tool("team_status",
         "Get current team configuration, agents, workspaces, and stop state.",
         {}),
]


def _list_teammates(t: Transport) -> str:
    try:
        from .record import Record
        load = Record(_team_dir(t)).load()
    except Exception:
        load = {}
    mates = t.teammates()
    rows = [f"- {a['name']}" + (f" (also '{a['alias']}')" if a.get("alias") else "")
            + f": {a.get('role', '')}" + _load_text(load.get(a["name"]))
            for a in mates]
    me, tail = getattr(t, "me", None), []
    if load.get(me):
        mine = load[me]["busy"]["hour"]
        others = [load[a["name"]]["busy"]["hour"] for a in mates if a["name"] in load]
        tail.append(f"- you ({me}){_load_text(load[me])}")
        if others:
            tail.append(f"Over the last hour you were busier than "
                        f"{sum(o < mine for o in others)} of your {len(others)} teammates.")
    try:
        from . import channels
        op = roster_lib.operator(channels._roster_doc(_team_dir(t)))
    except Exception:
        op = {"name": "", "handles": []}
    handles = " or ".join(f"'{h}'" for h in op.get("handles") or [])
    who = f" -- {op['name']}; to={handles} reaches them too" if op.get("name") else ""
    return "\n".join(rows + [f"- user: the human you work for{who}"] + tail)


def _load_text(load: dict | None) -> str:
    """ -- working, 2 waiting; busy 85% of the last hour, 40% of the day"""
    if not load:
        return ""
    now = "working" if load["working"] else "idle"
    waiting = f", {load['waiting']} waiting" if load["waiting"] else ""
    busy = load["busy"]
    return (f" -- {now}{waiting}; busy {busy['hour']:.0%} of the last hour, "
            f"{busy['day']:.0%} of the day")


def _passive(m) -> bool:
    """A channel post that did not mention its reader: the bulk of a deep
    inbox, and what can be counted, or marked read, without being read."""
    return bool(m.channel) and not m.wakes and m.kind != "blocker"


def _check_inbox(t: Transport, a: dict | None = None) -> str:
    a = a if isinstance(a, dict) else {}
    msgs = steer.already_read(_team_dir(t), t.me, t.fetch())
    notes = []
    chan = str(a.get("ack_channel") or "").strip().lstrip("#")
    before = str(a.get("ack_older_than") or "").strip()
    if chan or before:
        # An agent 334 posts behind spent its turn reading them a few at a
        # time, until its context ran out and the turn failed -- and the
        # failed turn put them all back.
        drop = [m for m in msgs if _passive(m) and (not chan or chan in ("*", m.channel))
                and (not before or str(m.ts or "") < before)]
        if drop and hasattr(t, "acknowledge") and callable(t.acknowledge):
            t.acknowledge(drop)
            gone = {id(m) for m in drop}
            msgs = [m for m in msgs if id(m) not in gone]
        notes.append(f"[marked {len(drop)} channel post(s) that did not mention you read, "
                     f"unseen]")
        if not a.get("summary"):
            left = _counts(msgs)
            return "\n".join(notes + ([f"[still unread: {left}]"] if left else ["[inbox empty]"]))
    if not msgs:
        return "\n".join(notes + ["[inbox empty]"])
    if a.get("summary"):
        rest = [m for m in msgs if _passive(m)]
        msgs = [m for m in msgs if not _passive(m)]
        if rest:
            notes.append(f"[not shown, still unread: {_counts(rest)}. check_inbox() reads "
                         f"them; check_inbox(ack_channel=...) marks a channel's read unseen]")
        if not msgs:
            return "\n".join(notes + ["[nothing for you directly]"])
    text = _deliver(t, msgs)
    return "\n".join(notes + [text]) if notes else text


def _counts(msgs) -> str:
    """'#billing: 12 work, 3 status; 1 direct' for a list of messages."""
    by: dict[str, dict[str, int]] = {}
    for m in msgs:
        where = f"#{m.channel}" if m.channel else "direct"
        by.setdefault(where, {})
        by[where][m.kind] = by[where].get(m.kind, 0) + 1
    return "; ".join(f"{w}: " + ", ".join(f"{n} {k}" for k, n in sorted(ks.items()))
                     for w, ks in sorted(by.items()))


def _deliver(t: Transport, msgs) -> str:
    # Oldest first, and only as many as fit inline; only those are marked
    # read, so the rest are still there on the next call.
    blocks = [m.render() for m in msgs]
    limit = mcp_base.OUTPUT_BYTES
    if limit > 0 and len(blocks[0].encode("utf-8")) > limit - 200:
        # One message longer than the limit would be cut, and it is marked
        # read with the rest of it unseen. Its full text goes into the
        # agent's own workspace first -- the one place every runner lets the
        # agent read -- and the inline copy says where.
        saved = _save_long_message(t, msgs[0])
        if saved:
            blocks[0] = (f"[this message is longer than the inline limit; the full "
                         f"text is in {saved}]\n" + blocks[0])
    text, shown = fit(blocks, "[{n} more unread: call check_inbox again]")
    if hasattr(t, "acknowledge") and callable(t.acknowledge):
        # Receipt first: if this turn fails, the supervisor gives back what
        # it took -- including mail that arrived after the turn began.
        try:
            from . import receipts
            receipts.record(_team_dir(t), t.me, msgs[:shown])
        except Exception:
            pass
        t.acknowledge(msgs[:shown])
    return text


def _save_long_message(t: Transport, m) -> str | None:
    try:
        from . import scope
        d = scope.load().agent_workspace(t.me) / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        stamp = re.sub(r"[^0-9A-Za-z]+", "", m.ts or "")[:14] or str(int(time.time()))
        path = d / f"{stamp}-{re.sub(r'[^A-Za-z0-9_-]', '_', m.sender)}.txt"
        path.write_text(m.render() + "\n", encoding="utf-8")
        return str(path)
    except Exception:
        return None


def _team_dir(t: Transport) -> Path:
    if hasattr(t, "dir") and t.dir:
        return Path(t.dir)
    env = os.environ.get("ATEAM_TEAM_DIR")
    if env:
        return Path(env)
    from . import scope
    return scope.load().team_dir()


def _reviews_path(t: Transport) -> Path:
    return _team_dir(t) / "reviews.jsonl"


from .activity import author_activity as _author_activity  # noqa: E402
from .activity import episode_start as _episode_start  # noqa: E402
from .activity import jsonl as _jsonl  # noqa: E402


def _extract_crash_detail(proc: subprocess.CompletedProcess) -> str:
    combined = f"{proc.stdout}\n{proc.stderr}".strip()
    if proc.returncode == 5 or "no tests ran" in combined:
        return "no tests collected"

    e_lines = [
        line.strip()[4:].strip()
        for line in combined.splitlines()
        if line.strip().startswith("E   ")
    ]
    if e_lines:
        first_line = e_lines[-1].splitlines()[0].strip()
        if first_line:
            return first_line[:120]

    for line in combined.splitlines():
        line_s = line.strip()
        for err_prefix in ("SyntaxError:", "ModuleNotFoundError:", "ImportError:", "NameError:", "TypeError:", "ValueError:"):
            if err_prefix in line_s:
                idx = line_s.index(err_prefix)
                return line_s[idx:].strip()[:120]

    for line in combined.splitlines():
        line_s = line.strip()
        if "ERROR collecting" in line_s:
            return line_s.strip("_ ")

    if "error during collection" in combined or "errors during collection" in combined:
        return "collection error"

    return f"exit code {proc.returncode}"


_PROOF_PY: tuple = ()          # resolved once; probing costs a subprocess


def _proof_interpreter() -> tuple:
    """An interpreter that can actually run pytest, and what was tried.

    The proof gate is the one thing in this server that needs a third-party
    package, and the plugin install is deliberately dependency-free -- pure
    stdlib under a bare system python3. Where those two meet, pytest is absent,
    and the gate used to report that as `proof_file did not pass (exit code
    1)`. Measured on an installed plugin: a proof file containing one passing
    test came back rejected, with the real reason -- "No module named pytest"
    -- on a stderr nobody reads.

    That is the failure this whole project is about, sitting inside its most
    load-bearing check: a check that could not run, reported as a check that
    found something. An agent reading that error does the rational thing and
    rewrites a proof that was fine.

    So: find an interpreter that can import pytest, or say plainly that the
    gate did not run. Never both silently.
    """
    global _PROOF_PY
    if _PROOF_PY:
        return _PROOF_PY

    candidates, tried = [], []
    env_py = os.environ.get("ATEAM_PROOF_PYTHON")
    if env_py:
        candidates.append(env_py)
    # The repo this module lives in, then the working tree the agent is in.
    # Never a machine-specific absolute path: this file travels, and one that
    # was baked in shipped to a machine where the path did not exist.
    candidates.append(str(_REPO_ROOT / ".venv" / "bin" / "python"))
    candidates.append(str(Path.cwd() / ".venv" / "bin" / "python"))
    candidates.append(sys.executable)

    for c in candidates:
        if c in tried:
            continue
        tried.append(c)
        if c != sys.executable and not Path(c).exists():
            continue
        try:
            probe = subprocess.run([c, "-c", "import pytest"],
                                   stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            _PROOF_PY = (c, tried)
            return _PROOF_PY
    return (None, tried)


def _record_review(t: Transport, a: dict) -> str:
    what = a.get("what", "")
    if not isinstance(what, str) or not what.strip():
        return "[error: what is required and cannot be empty]"
    what = what.strip()

    # A review of your own work is not a review. The first cold-start
    # convergence run satisfied the gate exactly that way -- the manager
    # approved her own audit -- and nothing structural could see it, because
    # the record had a reviewer and no author. The reviewer's identity comes
    # from the session, not from this argument, so the check cannot be
    # satisfied by misstating who you are.
    #
    # Misstating who DID the work was the remaining hole, and it was not
    # theoretical: a manager recorded author="coder" for an episode in which
    # coder was never woken and made zero tool calls, and the literal string
    # "unknown" passed too. "Visible on the bus" is not the same as checked,
    # and nothing was reading the bus to check it. These three tests are that
    # reading -- on the roster, not yourself, and demonstrably active.
    author = a.get("author", "")
    if not isinstance(author, str) or not author.strip():
        return ("[error: author is required — name the agent whose work this "
                "review verifies]")
    author = author.strip()
    if author == t.me:
        return ("[error: you cannot review your own work — route it to a "
                "teammate for independent review]")

    # Teammates, not the whole roster: the author is by definition someone
    # other than you. An unreadable or single-agent roster names nobody this
    # could discriminate between, so the check is skipped rather than guessed.
    try:
        teammate_names = {a_["name"] for a_ in t.teammates()}
    except Exception:
        teammate_names = set()
    if teammate_names and author not in teammate_names:
        known = ", ".join(sorted(teammate_names))
        return (f"[error: '{author}' is not a teammate on this roster. Name "
                f"the agent whose work you are reviewing: {known}]")

    team_dir = _team_dir(t)
    since = _episode_start(team_dir)
    verifiable, evidence = _author_activity(team_dir, author, since)
    if verifiable and not evidence:
        window = f" since {since}" if since else ""
        return (f"[error: '{author}' has no recorded activity{window} — no bus "
                f"messages, no turns, no tool calls. A review names the agent "
                f"whose work it verifies; if you did this work yourself it "
                f"cannot be reviewed by you, and if a teammate did it, they "
                f"have not run yet]")
    author_verified = bool(evidence)

    verdict = a.get("verdict", "")
    if verdict not in ("approved", "changes_requested"):
        return f"[error: verdict must be 'approved' or 'changes_requested', got {verdict!r}]"
    found = _finding_list(t, a)
    if isinstance(found, str):
        return found
    a = {**a, "_finding_list": found}

    # A document is reviewed against what was asked for, not by a test: each
    # requirement is matched to a passage the reviewer quotes from the
    # deliverable, and the gate checks every quote is really there. The proof
    # gate alone could only show facts were right, never that the report
    # answered the question it was meant to.
    fit = None
    if a.get("criteria") is not None or a.get("deliverable"):
        fit = _check_fit(a, team_dir, verdict)
        if isinstance(fit, str):
            return fit
    proof_file = a.get("proof_file")
    if fit is not None and (proof_file is None or (isinstance(proof_file, str)
                                                   and not proof_file.strip())):
        return _write_fit_review(t, a, team_dir, author, author_verified, what,
                                 verdict, fit)
    if proof_file is None:
        return ("[error: proof_file is required and cannot be empty -- or, for a "
                "document, pass deliverable and criteria instead]")
    if not isinstance(proof_file, str) or not proof_file.strip():
        return "[error: proof_file is required and cannot be empty]"
    proof_file = proof_file.strip()

    proof_path = Path(proof_file)
    if proof_path.is_absolute():
        if not proof_path.is_file():
            return f"[error: proof_file not found or not a file: '{proof_file}']"
    else:
        team_dir = _team_dir(t)
        if (Path.cwd() / proof_path).is_file():
            proof_path = (Path.cwd() / proof_path).resolve()
        elif (team_dir / proof_path).is_file():
            proof_path = (team_dir / proof_path).resolve()
        elif (_REPO_ROOT / proof_path).is_file():
            proof_path = (_REPO_ROOT / proof_path).resolve()
        else:
            return f"[error: proof_file not found or not a file: '{proof_file}']"

    python_bin, tried = _proof_interpreter()
    if python_bin is None:
        return ("[error: the review gate could not run: no interpreter with "
                "pytest was found, so this proof was never executed and the "
                "review has NOT been recorded. This is an environment failure, "
                "not a verdict on the work. Tried: " + ", ".join(tried) +
                ". Set ATEAM_PROOF_PYTHON to a python that can "
                "`import pytest`.]")

    try:
        proc = subprocess.run(
            [python_bin, "-m", "pytest", str(proof_path), "-q"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        return "[error: verification failed: proof_file timed out after 30s]"
    except Exception as e:
        return f"[error: verification failed: could not execute proof_file: {e}]"

    if verdict == "approved":
        if proc.returncode == 5 or "no tests ran" in proc.stdout:
            return "[error: verification failed: proof_file contained no tests]"
        if proc.returncode != 0 or "passed" not in proc.stdout:
            details = f"{proc.stdout}\n{proc.stderr}".strip()
            if details:
                return f"[error: verification failed: proof_file did not pass (exit code {proc.returncode})]\n{details}"
            return f"[error: verification failed: proof_file did not pass (exit code {proc.returncode})]"
    elif verdict == "changes_requested":
        if proc.returncode == 0:
            return "[error: proof_file passed cleanly; changes_requested requires a failing reproduction case]"
        if proc.returncode == 5 or "no tests ran" in proc.stdout:
            return "[error: proof_file crashed or failed collection (no tests collected); changes_requested requires an executed failing assertion]"

        has_collection_err = (
            "ERROR collecting" in proc.stdout
            or "error during collection" in proc.stdout
            or "errors during collection" in proc.stdout
            or "ERROR collecting" in proc.stderr
            or "error during collection" in proc.stderr
            or "errors during collection" in proc.stderr
        )
        has_failed = "FAILED" in proc.stdout or "failed" in proc.stdout

        if proc.returncode != 1 or has_collection_err or not has_failed:
            err_detail = _extract_crash_detail(proc)
            return f"[error: proof_file crashed or failed collection ({err_detail}); changes_requested requires an executed failing assertion]"

    cases_summary = proc.stdout.strip() or proc.stderr.strip()
    findings = a.get("findings", "")
    findings_str = findings.strip() if isinstance(findings, str) else str(findings)

    rev_path = _reviews_path(t)
    rev_path.parent.mkdir(parents=True, exist_ok=True)
    task_id = a.get("task_id") if isinstance(a.get("task_id"), str) else ""
    task_id = task_id.strip() or None
    entry = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": "work",
        "reviewer": t.me,
        "author": author,
        "task_id": task_id,
        # False means nothing could be read, not that the author was idle --
        # an idle author is refused above and never reaches this line.
        "author_verified": author_verified,
        "what": what,
        "verdict": verdict,
        "proof_file": proof_file,
        "cases_tried": cases_summary,
        "findings": findings_str or _findings_text(a.get("_finding_list")),
    }
    if a.get("_finding_list"):
        entry["finding_list"] = a["_finding_list"]
    with rev_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

    caveat = "" if author_verified else (
        f" [{author}'s activity could not be verified: no bus, event or audit "
        f"record was readable]")

    # The verdict reaches the author as one message of kind "review", and
    # the task's creator if that is someone else -- instead of the reviewer
    # spending a turn to forward it and the author a turn to acknowledge.
    told = _notify_review(t, entry)
    told_note = f" [{', '.join(told)} notified]" if told else ""
    return (f"[review recorded: {verdict} for '{what}' with proof "
            f"{proof_file}]{caveat}{told_note}")


def _finding_list(t: Transport, a: dict):
    """The review's structured findings, checked: [{id, round, axis,
    severity, text}], None for none, or an error to return.

    Findings were one string; a team wrote "F<n> [R1|comms|BLK] + WHY" by
    hand into it, and nothing checked it, answered it or counted it. A
    plain string still works: the review is just untagged."""
    raw = a.get("finding_list")
    if raw is None and isinstance(a.get("findings"), list):
        raw = a["findings"]
    if raw is None or raw == []:
        return None
    if not isinstance(raw, list) or not all(isinstance(f, dict) for f in raw):
        return "[error: finding_list is a list of {id, text, axis, severity, round}]"
    task_id = str(a.get("task_id") or "").strip()
    what = str(a.get("what") or "").strip()
    earlier = sum(1 for r in _read_reviews(t)
                  if (task_id and r.get("task_id") == task_id)
                  or (not task_id and r.get("what") == what))
    out, ids = [], set()
    for n, f in enumerate(raw, 1):
        text = str(f.get("text") or "").strip()
        if not text:
            return f"[error: finding {n} has no text]"
        fid = str(f.get("id") or f"F{n}").strip()
        if fid in ids:
            return f"[error: two findings have the id {fid}]"
        ids.add(fid)
        rnd = f.get("round", earlier + 1)
        if not isinstance(rnd, int) or isinstance(rnd, bool) or rnd < 1:
            return f"[error: finding {fid}: round is a whole number from 1]"
        out.append({"id": fid, "round": rnd, "axis": str(f.get("axis") or "").strip() or None,
                    "severity": str(f.get("severity") or "").strip() or None, "text": text})
    return out


def _findings_text(found) -> str:
    return "; ".join(f"{f['id']}" + (f" [{f['axis']}]" if f.get("axis") else "") + f" {f['text']}"
                     for f in found or [])


def _read_reviews(t: Transport) -> list[dict]:
    try:
        return [json.loads(l) for l in _reviews_path(t).read_text(encoding="utf-8").splitlines()
                if l.strip()]
    except (OSError, ValueError):
        return []


ANSWERS = "finding_answers.jsonl"


def _answer_finding(t: Transport, a: dict) -> str:
    task_id = str(a.get("task_id") or "").strip()
    fid = str(a.get("finding_id") or "").strip()
    why = str(a.get("why") or "").strip()
    if not (task_id and fid and why):
        return "[error: task_id, finding_id and why are required]"
    review = next((r for r in reversed(_read_reviews(t)) if r.get("task_id") == task_id
                   and any(f.get("id") == fid for f in r.get("finding_list") or [])), None)
    if review is None:
        known = sorted({f.get("id") for r in _read_reviews(t) if r.get("task_id") == task_id
                        for f in r.get("finding_list") or []})
        return (f"[error: no review of task {task_id} has a finding {fid!r}"
                + (f"; its findings: {', '.join(known)}" if known else
                   "; its reviews have no listed findings") + "]")
    if t.me not in (review.get("author"), "user"):
        return (f"[error: {fid} is a finding on {review.get('author')}'s work; the author "
                f"answers it]")
    row = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "task_id": task_id, "finding_id": fid,
           "review_ts": review.get("ts"), "by": t.me, "why": why,
           "change": str(a.get("change") or "").strip()}
    path = _team_dir(t) / ANSWERS
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return f"[answered {fid} of the review of task {task_id}]"


def _notify_review(t: Transport, entry: dict) -> list[str]:
    """Send the verdict to the author, and to the task's creator if someone
    else, as one message of kind "review"; return who was told."""
    task_id, findings = entry.get("task_id"), entry.get("findings") or ""
    notice = (f"Review of '{entry['what']}': {entry['verdict']}."
              + (f" Findings: {findings}" if findings else "")
              + (f" (task {task_id})" if task_id else ""))
    told = []
    for who in dict.fromkeys([entry["author"], _task_creator(t, task_id)]):
        if who and who not in (t.me, "user"):
            try:
                t.send_kind(who, notice, kind="review", task_id=task_id)
                told.append(who)
            except Exception:
                pass
    return told


def _task_creator(t: Transport, task_id: str | None) -> str | None:
    if not task_id:
        return None
    try:
        from . import tasks as tasks_lib
        task = tasks_lib.get(_team_dir(t), task_id)
        return task.get("created_by") if task else None
    except Exception:
        return None


def _send(t: Transport, a: dict) -> str:
    """send_to_teammate: policy, the review gate on deliverables, and an
    honest status -- the message is in an inbox, and whether anyone will
    wake its recipient is a fact this process can check."""
    to, content = _args("send_to_teammate", a, "to", "content")
    kind = (a.get("kind") or "work").strip().lower() if isinstance(a.get("kind"), str) else "work"
    if kind not in KINDS:
        return (f"[error: kind must be one of {', '.join(KINDS)}, not {kind!r}]")
    task_id = a.get("task_id").strip() if isinstance(a.get("task_id"), str) else None
    if to != "user":
        # A handle -- "Ada" for at-Ada, an alias, or the operator's own
        # name, which means the user.
        from . import channels
        doc = channels._roster_doc(_team_dir(t))
        to = roster_lib.resolve_name(to, channels._roster_agents(_team_dir(t)),
                                     roster_lib.aliases(doc)) or to
    refusal = policy.check_tool_policy(t.me, "send_to_teammate", {"to": to, "content": content},
                                       team_dir=_team_dir(t), check_paths=False)
    if refusal:
        return refusal
    if to == "user" and task_id:
        try:
            from . import tasks as tasks_lib
            task = tasks_lib.get(_team_dir(t), task_id)
        except Exception:
            task = None
        if task and task.get("requires_review") and \
                not tasks_lib.approved_review_for(_team_dir(t), task_id):
            return (f"[refused: task {task_id} requires an approved review before "
                    f"its result goes to the user, and none names it. Have a "
                    f"teammate record_review(..., task_id='{task_id}') first]")
    meta = {}
    scored = None
    if to == "user":
        predicted, refusal = _prediction(t, a)
        if refusal:
            return refusal
        if predicted:
            meta["predicted"] = predicted
        from . import operator_model
        scored = operator_model.score(_team_dir(t), t.me, content, predicted)
        hold = operator_model.held(_team_dir(t), t.me, content, scored)
        if hold:
            return hold
    thread = a.get("thread").strip() if isinstance(a.get("thread"), str) and a.get("thread").strip() else None
    if thread:
        try:
            out = t.send(to, content, kind=kind, task_id=task_id or None, thread=thread, **meta)
        except TypeError:
            out = t.send_kind(to, f"[thread {thread}] {content}", kind=kind, task_id=task_id or None)
    else:
        out = t.send_kind(to, content, kind=kind, task_id=task_id or None, **meta)
    if not out.startswith("[error"):
        who = heartbeat.describe(_team_dir(t))
        if scored:
            from . import operator_model
            operator_model.log(_team_dir(t), _last_sent(_team_dir(t), t.me, to), t.me, scored)
        if to == "user":
            out = "[queued for the user; they read it when they next look]"
        elif to in roster_lib.person_ids(channels_doc(_team_dir(t))):
            out = (f"[queued for {to}, a person, not an agent: nothing wakes them, so they "
                   f"read it when they next look. Carry on rather than wait for it]")
        elif kind in ("ack", "fyi", "status"):
            out = f"[queued for {to} as {kind}; they will read it on their next wake, which this does not cause]"
        else:
            out = f"[queued for {to}; {who}]"
    return out


def channels_doc(team_dir) -> dict:
    from . import channels
    return channels._roster_doc(team_dir)


def _prediction(t: Transport, a: dict, required: bool = True) -> tuple[str | None, str | None]:
    """(the message's predicted operator reaction, a refusal): refused when
    the roster's operator_predictions asks for one and none was given."""
    raw = a.get("predicted")
    predicted = " ".join(raw.split())[:300] if isinstance(raw, str) and raw.strip() else None
    if predicted or not required:
        return predicted, None
    from . import predictions
    if predictions.config(_team_dir(t)).get("require"):
        return None, ("[refused: this team predicts the operator's reaction to every message "
                      "to them: pass predicted, one line on how you expect them to react]")
    return None, None


def _mark_prediction(t: Transport, a: dict) -> str:
    from . import predictions
    try:
        row = predictions.mark(_team_dir(t), str(a.get("msg_id") or "").strip(),
                               str(a.get("verdict") or ""), t.me, str(a.get("why") or ""))
    except predictions.PredictionError as e:
        return f"[error: {e}]"
    return f"[marked {row['msg_id']} a {row['verdict']}]"


def _post_to_channel(t: Transport, a: dict) -> str:
    from . import channels
    chan, content = _args("post_to_channel", a, "channel", "content")
    kind = (a.get("kind") or "work").strip().lower() if isinstance(a.get("kind"), str) else "work"
    if kind not in KINDS:
        return f"[error: kind must be one of {', '.join(KINDS)}, not {kind!r}]"
    thread = a.get("thread").strip() if isinstance(a.get("thread"), str) and a.get("thread").strip() else None
    task_id = a.get("task_id").strip() if isinstance(a.get("task_id"), str) else None
    td = _team_dir(t)
    doc = channels._roster_doc(td)
    if doc.get("operator_mention_refuse"):
        mid = channels.operator_named_mid_text(content, doc)
        if mid:
            return (f"[refused: @{mid[0]} in the middle of a post reads as calling the operator. "
                    f"If you are writing about them, put it in backticks (`@{mid[0]}`); if this "
                    f"is for them, start the post with @{mid[0]}]")
    to_operator = "user" in channels.mentioned(
        content, [], channels._roster_agents(td), roster_lib.aliases(doc),
        channels.operator_leading_only(doc))
    predicted, refusal = _prediction(t, a, required=to_operator)
    if refusal:
        return refusal
    if not thread and task_id:
        thread = _task_thread(td, task_id, chan.lstrip("#"))
    again = _posted_already(td, t.me, chan.lstrip("#"), content, thread)
    if again:
        where = "in that thread" if thread else "at the top of the channel"
        return (f"[refused: you posted this to #{chan.lstrip('#')} {again['ago']} ago as id "
                f"{again['id']}, {where}, and it is there. If it belongs in a thread, post one "
                f"line there (thread=<id of the thread's first message>) saying so; do not "
                f"post the whole message again]")
    scored = None
    if to_operator:
        from . import operator_model
        scored = operator_model.score(td, t.me, content, predicted, chan.lstrip("#"), thread)
        hold = operator_model.held(td, t.me, content, scored)
        if hold:
            return hold
    try:
        out = channels.post(t, td, chan, content, kind=kind, thread=thread,
                            task_id=task_id or None, predicted=predicted)
    except channels.ChannelError as e:
        return f"[refused: {e}]"
    if scored:
        from . import operator_model
        operator_model.log(td, out.get("id"), t.me, scored)
    woke = ", ".join(out["woke"]) or "nobody (no one was mentioned)"
    return (f"[posted to #{out['channel']} as id {out['id'] or '?'}; it wakes {woke}; "
            f"the other members read it on their next wake]")


def _last_sent(td, me: str, to: str) -> str | None:
    """The id of `me`'s latest direct message to `to`, from the record."""
    from . import logtail
    for r in logtail.newest(Path(td) / "bus.jsonl", contains=f'"from": "{me}"'.encode()):
        if r.get("from") == me and r.get("to") == to and not r.get("channel"):
            return r.get("id")
    return None


#: How far back an agent's own post counts as the one it is about to repeat.
REPOST_WINDOW_S = 15 * 60


def _task_thread(td, task_id: str, chan: str) -> str | None:
    """The thread a task was linked to in this channel, so a post about the
    task lands in it when the agent leaves thread out."""
    try:
        from . import tasks as tasks_lib
        task = tasks_lib.get(td, task_id) or {}
    except Exception:
        return None
    return task.get("thread") if task.get("thread") and task.get("channel") == chan else None


def _posted_already(td, me: str, chan: str, content: str, thread: str | None) -> dict | None:
    """The same post by the same agent to the same place within the last
    REPOST_WINDOW_S: {"id", "ago"}, else None. Seen live: an agent that
    believed its reply had missed the thread posted it four more times at
    the top of the channel, waking the same teammate each time."""
    from . import logtail
    same = " ".join(content.split())
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - REPOST_WINDOW_S))
    for r in logtail.newest(Path(td) / "bus.jsonl", contains=f'"from": "{me}"'.encode()):
        if str(r.get("ts") or "") < cutoff:
            return None
        if r.get("from") == me and r.get("channel") == chan and (r.get("thread") or None) == thread \
                and " ".join(str(r.get("content") or "").split()) == same:
            then = time.mktime(time.strptime(r["ts"], "%Y-%m-%d %H:%M:%S"))
            mins = max(0, int((time.time() - then) // 60))
            return {"id": r.get("id"), "ago": f"{mins} min" if mins else "under a minute"}
    return None


def _list_channels(t: Transport) -> str:
    from . import channels
    chans = channels.active(_team_dir(t))
    mine = [(n, c) for n, c in sorted(chans.items()) if t.me in c.get("members", [])]
    if not mine:
        return "[you are in no channels]"
    return "\n".join(f"- #{n}: {', '.join(c.get('members', []))}"
                     + (f" -- {c['topic']}" if c.get("topic") else "")
                     + _wake_text(c.get("wake"), t.me) for n, c in mine)


def _wake_text(wake, me: str) -> str:
    """ (every post wakes docs, no mention needed)"""
    if not wake:
        return ""
    names = ["you" if a == me else a for a in wake]
    return f" (every post wakes {', '.join(names)}, no mention needed)"


def _resolve_deliverable(raw: str, team_dir: Path) -> Path | None:
    p = Path(raw).expanduser()
    for cand in ([p] if p.is_absolute() else [Path.cwd() / p, team_dir / p, _REPO_ROOT / p]):
        if cand.is_file():
            return cand.resolve()
    return None


def _norm_text(text: str) -> str:
    return " ".join((text or "").replace("\u2019", "'").replace("\u201c", '"')
                    .replace("\u201d", '"').split()).lower()


def _check_fit(a: dict, team_dir: Path, verdict: str):
    """Check a document-fit review. Returns [checked criteria] or an error."""
    raw = a.get("deliverable")
    if not isinstance(raw, str) or not raw.strip():
        return "[error: a criteria review needs deliverable: the path of the document reviewed]"
    path = _resolve_deliverable(raw.strip(), team_dir)
    if path is None:
        return f"[error: deliverable not found or not a file: '{raw.strip()}']"
    criteria = a.get("criteria")
    if isinstance(criteria, str):
        try:
            criteria = json.loads(criteria)
        except ValueError:
            return "[error: criteria must be a list of {requirement, quote} (or {requirement, met: false, why})]"
    if not isinstance(criteria, list) or not criteria:
        return ("[error: criteria is required: one {requirement, quote} per thing the "
                "work was asked to do, the quote copied from the deliverable]")
    try:
        body = _norm_text(path.read_text(encoding="utf-8", errors="replace"))
    except OSError as e:
        return f"[error: could not read deliverable: {e}]"
    checked, unmet = [], []
    for i, c in enumerate(criteria, 1):
        if not isinstance(c, dict) or not str(c.get("requirement") or "").strip():
            return f"[error: criterion {i} needs a requirement]"
        req = str(c["requirement"]).strip()
        if c.get("met") is False:
            if not str(c.get("why") or "").strip():
                return f"[error: criterion {i} ({req[:60]}) is marked unmet; say why]"
            unmet.append(req)
            checked.append({"requirement": req, "met": False, "why": str(c["why"]).strip()})
            continue
        quote = str(c.get("quote") or "").strip()
        if len(quote) < 12:
            return (f"[error: criterion {i} ({req[:60]}) needs a quote: copy at least a "
                    f"sentence from the deliverable that meets it]")
        if _norm_text(quote) not in body:
            return (f"[error: verification failed: criterion {i} ({req[:60]}) quotes text "
                    f"that is not in {path.name}: {quote[:80]!r}]")
        checked.append({"requirement": req, "met": True, "quote": quote})
    if verdict == "approved" and unmet:
        return f"[error: approved with unmet criteria: {'; '.join(unmet)[:200]}]"
    if verdict == "changes_requested" and not unmet:
        return ("[error: changes_requested needs at least one criterion marked "
                "met: false, with why]")
    return {"deliverable": str(path), "criteria": checked}


def _write_fit_review(t: Transport, a: dict, team_dir: Path, author: str,
                      author_verified: bool, what: str, verdict: str, fit: dict) -> str:
    findings = a.get("findings", "")
    task_id = a.get("task_id") if isinstance(a.get("task_id"), str) else ""
    entry = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "work", "reviewer": t.me,
        "author": author, "task_id": task_id.strip() or None,
        "author_verified": author_verified, "what": what, "verdict": verdict,
        "proof_file": None, "deliverable": fit["deliverable"], "criteria": fit["criteria"],
        "cases_tried": f"{sum(1 for c in fit['criteria'] if c['met'])} of "
                       f"{len(fit['criteria'])} requirements matched to quoted passages",
        "findings": (findings.strip() if isinstance(findings, str) else str(findings))
                    or _findings_text(a.get("_finding_list")),
    }
    if a.get("_finding_list"):
        entry["finding_list"] = a["_finding_list"]
    path = _reviews_path(t)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    told = _notify_review(t, entry)
    return (f"[review recorded: {verdict} for '{what}' by {t.me}; "
            f"{entry['cases_tried']} in {Path(fit['deliverable']).name}]"
            + (f" [{', '.join(told)} notified]" if told else ""))


def _list_retros(t: Transport) -> str:
    from . import retro_store
    team_dir = _team_dir(t)
    lines = ["# Retrospectives", ""]
    report = team_dir / "retro.md"
    try:
        head = [l for l in report.read_text(encoding="utf-8").splitlines() if l.strip()]
        outcome = next((l for l in head if l.startswith("**Norm change") or
                        l.startswith("**No norm") or l.startswith("**FAILED")), None)
        lines.append(f"Latest report: {head[0] if head else report}"
                     + (f" — {outcome}" if outcome else ""))
    except OSError:
        lines.append("No retrospective report has been written yet.")
    answers = retro_store.latest_by_agent(team_dir)
    if not answers:
        lines.append("No recorded answers yet (record_retro writes them).")
    for agent, rec in sorted(answers.items()):
        lines.append(f"\n## {agent} ({rec.get('ts', '')}, {rec.get('role', 'participant')})")
        lines.append(retro_store.as_reflection(rec))
    return "\n".join(lines)


def _record_retro(t: Transport, a: dict) -> str:
    """Write one agent's retrospective answers where the retro can read them.

    Validation lives in retro_store and runs here, at recording time, so a
    stub comes back while the agent still has the context to answer properly.
    """
    from . import retro_store
    return retro_store.record(
        _team_dir(t), t.me,
        a.get("went_well", ""), a.get("did_not", ""),
        a.get("should_change", ""),
        role=str(a.get("role") or "participant"))


def _list_reviews(t: Transport, task_id: str = "") -> str:
    rev_path = _reviews_path(t)
    if not rev_path.exists():
        return "[no reviews recorded]"
    try:
        content = rev_path.read_text(encoding="utf-8").strip()
    except OSError as e:
        return f"[error reading reviews: {e}]"
    if not content:
        return "[no reviews recorded]"

    reviews = []
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            reviews.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    if task_id:
        reviews = [r for r in reviews if r.get("task_id") == task_id]
        if not reviews:
            return f"[no reviews recorded for {task_id}]"
    if not reviews:
        return "[no reviews recorded]"

    answers = {}
    try:
        for line in (_team_dir(t) / ANSWERS).read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            answers[(row.get("task_id"), row.get("finding_id"))] = row
    except OSError:
        pass

    # Newest first: the file only grows, and the recent ones are the ones
    # being asked about.
    blocks = []
    for r in reversed(reviews):
        lines = []
        ts = r.get("ts", "unknown")
        reviewer = r.get("reviewer", "unknown")
        what = r.get("what", "unknown")
        verdict = r.get("verdict", "unknown")
        proof = r.get("proof_file")
        cases = r.get("cases_tried", [])
        findings = r.get("findings", "")

        lines.append(f"- [{ts}] {reviewer} -> {verdict}: {what}")
        if proof:
            lines.append(f"  Proof file: {proof}")
        if isinstance(cases, list) and cases:
            lines.append("  Cases tried:")
            for c in cases:
                lines.append(f"  * {c}")
        elif cases:
            lines.append(f"  Cases tried: {cases}")
        if r.get("finding_list"):
            lines.append("  Findings:")
            for f in r["finding_list"]:
                tag = ", ".join(x for x in (f"round {f.get('round')}", f.get("axis"),
                                            f.get("severity")) if x)
                lines.append(f"  * {f.get('id')} [{tag}] {f.get('text')}")
                ans = answers.get((r.get("task_id"), f.get("id")))
                if ans:
                    lines.append(f"    answered by {ans['by']}: {ans['why']}"
                                 + (f" -- changed: {ans['change']}" if ans.get("change") else ""))
        elif findings:
            lines.append(f"  Findings: {findings}")
        blocks.append("\n".join(lines))
    text, _ = fit(blocks, "[{n} older reviews not shown; pass task_id to narrow]",
                  head="# Review records, newest first\n\n")
    return text


def _handle_grant_workspace(t: Transport, a: dict) -> str:
    from . import lifecycle
    ws = a.get("workspace")
    if not ws:
        return "[error: workspace is required]"
    try:
        res = lifecycle.grant_workspace(
            workspace=ws,
            agent=a.get("agent"),
            team_dir=_team_dir(t),
        )
        return json.dumps(res)
    except Exception as e:
        return f"[error: {e}]"


def _handle_revoke_workspace(t: Transport, a: dict) -> str:
    from . import lifecycle
    ws = a.get("workspace")
    if not ws:
        return "[error: workspace is required]"
    try:
        res = lifecycle.revoke_workspace(
            workspace=ws,
            agent=a.get("agent"),
            team_dir=_team_dir(t),
        )
        return json.dumps(res)
    except Exception as e:
        return f"[error: {e}]"


def _handle_stop_team(t: Transport, a: dict) -> str:
    from . import lifecycle
    try:
        res = lifecycle.stop_team(
            reason=a.get("reason", ""),
            team_dir=_team_dir(t),
        )
        return json.dumps(res)
    except Exception as e:
        return f"[error: {e}]"


def _handle_start_team(t: Transport, a: dict) -> str:
    from . import lifecycle
    try:
        res = lifecycle.start_team(team_dir=_team_dir(t))
        return json.dumps(res)
    except Exception as e:
        return f"[error: {e}]"


def _handle_team_status(t: Transport, a: dict) -> str:
    from . import lifecycle
    try:
        res = lifecycle.team_status(team_dir=_team_dir(t))
        return json.dumps(res)
    except Exception as e:
        return f"[error: {e}]"


class _BadArgs(Exception):
    """A tool call the model can fix, phrased so it can fix it."""


def _args(tool_name: str, a: dict, *names: str):
    """Pull required arguments, or raise _BadArgs naming the call that works.

    A bare `a["to"]` raises KeyError('to'), which the stdio loop renders as
    "[error: 'to']" -- a string that names no tool, no argument and no
    remedy. A manager on a host that does not inject tool schemas burned an
    entire run on nine consecutive delegation attempts against exactly that
    message, cycling argument shapes it had to guess. The most-used tool in
    the system had the least useful error.
    """
    missing = [n for n in names
               if not isinstance(a.get(n), str) or not a.get(n, "").strip()]
    if missing:
        sig = ", ".join(f"{n}=..." for n in names)
        raise _BadArgs(
            f"[error: {tool_name} is missing required argument(s): "
            f"{', '.join(missing)}. Call it as {tool_name}({sig}); every "
            f"argument is a string and none may be empty. "
            f"Got: {sorted(a) or 'no arguments'}]")
    return tuple(a[n].strip() if n != "content" else a[n] for n in names)


def main(transport: Transport, admin: bool = False):
    def _broadcast(a):
        refusal = policy.check_tool_policy(transport.me, "broadcast", {},
                                           team_dir=_team_dir(transport),
                                           check_paths=False)
        return refusal or transport.broadcast(*_args("broadcast", a, "content"))

    handlers = {
        "send_to_teammate": lambda a: _send(transport, a),
        "post_to_channel": lambda a: _post_to_channel(transport, a),
        "list_channels": lambda a: _list_channels(transport),
        "broadcast": _broadcast,
        "check_inbox": lambda a: _check_inbox(transport, a),
        "list_teammates": lambda a: _list_teammates(transport),
        "record_review": lambda a: _record_review(transport, a),
        "list_reviews": lambda a: _list_reviews(transport, str(a.get("task_id") or "").strip()),
        "answer_finding": lambda a: _answer_finding(transport, a),
        "mark_prediction": lambda a: _mark_prediction(transport, a),
        "record_retro": lambda a: _record_retro(transport, a),
        "list_retros": lambda a: _list_retros(transport),
    }
    tools = list(TOOLS)
    if admin and transport.supports_roster_admin:
        tools += ADMIN_TOOLS
        handlers["roster_add"] = lambda a: transport.roster_add(
            *_args("roster_add", a, "name", "role"))
        handlers["roster_remove"] = lambda a: transport.roster_remove(
            *_args("roster_remove", a, "name"))
        handlers["grant_workspace"] = lambda a: _handle_grant_workspace(transport, a)
        handlers["revoke_workspace"] = lambda a: _handle_revoke_workspace(transport, a)
        handlers["stop_team"] = lambda a: _handle_stop_team(transport, a)
        handlers["start_team"] = lambda a: _handle_start_team(transport, a)
        handlers["team_status"] = lambda a: _handle_team_status(transport, a)

    def dispatch(name, args):
        fn = handlers.get(name)
        if not fn:
            return (f"[error: unknown tool '{name}'. This server provides: "
                    f"{', '.join(sorted(handlers))}]")
        try:
            return fn(args)
        except _BadArgs as e:
            return str(e)

    try:
        serve(f"a-team-bus:{transport.me}", tools, dispatch,
              footer=lambda: steer.take_notes(_team_dir(transport), transport.me, transport))
    finally:
        transport.close()


if __name__ == "__main__":
    if len(sys.argv) == 3:                      # <team_dir> <agent_name>
        os.environ.setdefault("ATEAM_TEAM_DIR", sys.argv[1])
        me = sys.argv[2]
    else:
        me = os.environ.get("ATEAM_AGENT", "")
    if not me:
        sys.exit("ateam.mcp_bus: no agent identity. Pass <team_dir> <agent_name> "
                 "or set ATEAM_AGENT (and optionally ATEAM_TEAM_DIR).")
    main(load(me), admin=os.environ.get("ATEAM_ROSTER_ADMIN") == "1")
