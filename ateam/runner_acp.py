"""Runner for any agent harness that speaks ACP, the Agent Client Protocol.

    ATEAM_RUNNER=ateam.runner_acp:AcpRunner
    ATEAM_RUNNER_CONFIG='{"agent": "opencode"}'

or per agent, beside agents on other runtimes (runner_mixed):

    {"name": "coder", "runner": "ateam.runner_acp:AcpRunner",
     "model": "google/gemini-3.8-flash"}

a-team is not an agent harness. It keeps a team of durable agents, each of
which runs in one: Claude Code, Codex, agy -- and, through this runner, any
harness that speaks ACP (OpenCode, Grok Build, Goose, Gemini CLI, and the
adapters for others). ACP is the protocol editors use to drive agents: a
session, a prompt, a stream of what the agent does, a permission request
before a tool runs. That is enough for a teammate: the session survives
between turns, and `session/new` takes the MCP servers through which the
agent reaches the team's bus, memory and tasks.

Each turn starts the harness (`opencode acp`), resumes the agent's session,
sets its model, sends the wake, records what the agent does as it happens,
and exits, so a supervisor restart loses nothing. A new session's first
prompt carries the agent's brief: ACP has no system prompt of its own.

What ACP does not give, and what this runner therefore does not claim:

- Policy before every tool call. A client is asked only about the calls the
  harness asks permission for -- and then, for some tools, without their
  arguments. Those questions are answered from the team's policy. For
  OpenCode a plugin of a-team's (acp_plugins/opencode) checks every call with
  its full arguments, and keeps the keys that run agents out of the commands
  they run; for other harnesses, set their own permission mode to ask.
- Withholding a tool. `tools_off` refuses the call; the model still sees it.
- Containment. The harness runs commands as the supervisor's user.
- Quota. Token counts and cost are recorded when the harness reports them
  (OpenCode does); account limits are not reported over ACP.

Config (ATEAM_RUNNER_CONFIG or the roster's runner_config), all optional:

    {"agent": "opencode",              # a preset below, or:
     "command": ["/path/to/agent", "acp"],
     "env": {"NAME": "value"},         # added to the harness's environment
     "model": "provider/model",        # when the roster names none
     "models": ["provider/model"],     # offered without asking the harness
     "timeout": 600}

The harness's own configuration -- providers, sign-ins, AGENTS.md -- is
used as it is. Keys come from the supervisor's environment, never the
roster.
"""
import hashlib
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import config as cfg
from . import hook_pre_tool_use
from . import persona
from . import policy
from . import roster as roster_lib
from . import scope
from . import steer
from . import triggers
from .runner import Runner, capacity_note, with_retry

SERVERS = ("memory", "bus", "tasks", "self")

#: A handover (runner config "handover": {"at": tokens, "hard": tokens}).
#: Every step of a turn re-reads the whole conversation, so its cost grows
#: with the context: a coder's conversation that ran from 24k to 225k tokens
#: over 401 calls cost $12, 95% of it re-reading. Past "at", the agent is
#: told to reach a clean point and end its turn; once the turn ends it writes
#: a handover, the conversation is retired, and its next turn starts fresh
#: from the handover. Past "hard" the turn is cut where it stands, handed
#: over the same way, and its mail goes back for the fresh conversation.
HANDOVER_DIR = "handovers"
SOFT_NOTE = ("[a-team] Your conversation holds {used:,} tokens, and every step re-reads all "
             "of it. Finish the step you are on, leave the work where someone could pick it "
             "up (commit it, or note where it stands), and end your turn with a short reply. "
             "You will then write a handover and carry on in a fresh conversation.")
HANDOVER_PROMPT = """Your conversation has grown long, so you will continue this work in a fresh one. Everything above is about to be cleared. If you learned something worth keeping beyond this task, save it with save_memory first. Then write the handover your next self will start from: it will see only this note, your memories, the team's tools, and the same files.

Say, briefly and concretely:
- the goal you are working toward and who asked for it
- where things stand: what is done (with branch, commit, file paths), what is half done
- what you were about to do next, and the exact command or file
- facts you found that cost effort to learn: errors and their causes, test names, ids of tasks, messages and threads you must answer in
- anything you promised someone

Reply with the handover itself: no preamble, no advice for others. Plain text or short lists, as long as it needs to be and no longer."""
PROTOCOL_VERSION = 1

#: Harnesses by name. OpenCode has been run against this runner, and
#: `agy acp` (as a "command"); the others are their documented ACP commands.
PRESETS = {
    "opencode": {"command": ["opencode", "acp"], "plugin_dir": "opencode",
                 "env": {"OPENCODE_DISABLE_AUTOUPDATE": "1"}},
    "grok": {"command": ["grok", "agent", "stdio", "--no-auto-update"]},
    "goose": {"command": ["goose", "acp"]},
    "gemini": {"command": ["gemini", "--experimental-acp"]},
}

#: Keys that run agents, kept out of the commands agents run where the
#: harness lets us (OpenCode, through the plugin).
KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY",
        "OPENCODE_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY", "DEEPSEEK_API_KEY")

PLUGINS = Path(__file__).resolve().parent / "acp_plugins"


#: agy ends a turn its provider refused as if it had gone well: stopReason
#: end_turn, and the refusal as the agent's own words, "\n⚠ <text>\n".
_NOTICE = re.compile(r"(?:^|\n)[ \t]*\u26a0\ufe0f?[ \t]*([^\n]+?)\s*$")
_REFUSED = re.compile(
    r"You have exhausted your quota on this model\b|Our servers are experiencing high traffic\b"
    r"|Your AI credits balance is too low\b|Your organization is out of prepaid AI credits\b"
    r"|Your organization's prepaid balance is insufficient\b", re.I)


def refusal_in(text: str, patterns=(), idle: bool = False) -> str | None:
    """The provider's refusal a turn ended on, if its text ends with one.

    Only the last line counts, with its warning sign: what the harness got
    past is no failure, and an agent may write about quotas, or end on a
    warning of its own. `patterns` are a model pool's out_patterns. `idle`: the
    agent called no tool; then a warning alone, set off by line breaks as the
    harness sends it, is a refusal whatever its words."""
    m = _NOTICE.search(text or "")
    if not m:
        return None
    said = m[1]
    if _REFUSED.match(said) or any(re.search(p, said, re.I) for p in patterns):
        return said
    return said if idle and re.fullmatch(r"\n\u26a0[^\n]+\n", text) else None


class AcpError(RuntimeError):
    """An error answer from the harness: its message, worded so with_retry
    and the fallback can read it (a 429 says so)."""


def team_tool(name: str) -> str:
    """ateam_bus_send_to_teammate, as OpenCode names an MCP tool, is the
    policy's send_to_teammate."""
    for s in SERVERS:
        for prefix in (f"ateam_{s}_", f"ateam_{s}."):
            if name.startswith(prefix):
                return name[len(prefix):]
    # As other harnesses name one: mcp__ateam_bus__send_to_teammate,
    # ateam_bus/send_to_teammate, "send_to_teammate (ateam_bus MCP Server)".
    m = _LOOSE_BEFORE.fullmatch(name.strip()) or _LOOSE_AFTER.fullmatch(name.strip())
    if m and m[1] in policy.TEAM_TOOLS:
        return m[1]
    return name


_SERVER = r"ateam_(?:%s)" % "|".join(SERVERS)
_LOOSE_BEFORE = re.compile(r"(?:mcp[\W_]*)?" + _SERVER + r"(?:__|\W+)(\w+)(?:\s*\([^()]*\))?")
_LOOSE_AFTER = re.compile(r"(\w+)\s*\((?:from\s+)?" + _SERVER + r"\b[^()]*\)")


def unwrapped(name: str, args: dict) -> tuple[str, dict]:
    """The team tool a harness's one generic MCP tool is calling, or the call
    as it was given. agy reports every MCP call as call_mcp_tool, with
    {"ServerName": "ateam_bus", "ToolName": "send_to_teammate", "Arguments"}."""
    if re.fullmatch(_SERVER, str(_mcp_server(args) or "")):
        inner, inner_args = triggers.unwrap(name, args)
        if inner in policy.TEAM_TOOLS:
            return inner, inner_args
    return team_tool(name), args


def _mcp_server(args: dict) -> str | None:
    return next((args[k] for k in ("ServerName", "server_name", "serverName") if args.get(k)), None)


#: ACP's kinds of tool call, as names the policy knows.
KINDS = {"execute": "bash", "edit": "edit_file", "delete": "delete_file", "move": "move_file",
         "read": "read_file"}
_PATH_ARG = re.compile(r"path|file|dir|dest|target|^(from|to|source)$", re.I)


def policy_calls(name: str, kind: str, args: dict, call: dict, cwd: str) -> list[tuple[str, dict]]:
    """What the policy is asked about one permission request: [(tool, args)].

    The policy reads a tool's name, and ACP does not promise one: a title is
    for people ("Editing a.txt", or the command itself). What it does have is
    the call's kind and the files it is at, so those are asked about too."""
    cmd = next((args[k] for k in ("command", "cmd", "CommandLine", "commandLine") if args.get(k)), None)
    if isinstance(cmd, (list, tuple)):
        words = [str(c) for c in cmd]
        wrapped = len(words) == 3 and re.fullmatch(r"-[a-z]*c", words[1])       # bash -lc "..."
        cmd = words[2] if wrapped else shlex.join(words)
    tool, inner = unwrapped(name, args)
    if tool in policy.TEAM_TOOLS and not cmd:
        return [(tool, inner)]
    if _mcp_server(args) and not cmd:
        # Another server's tool: agy gives it the kind "execute", and it is
        # no shell command for all that.
        return [(tool, args)]
    out = [(tool, {**args, "command": cmd} if cmd else args)]
    if kind == "execute" or cmd:
        out.append(("bash", {**args, "command": str(cmd or name).strip().strip("`")}))
    elif kind in KINDS:
        paths = [x.get("path") for part in ("locations", "content") for x in call.get(part) or []
                 if isinstance(x, dict)]
        paths += [v for k, v in args.items() if _PATH_ARG.search(k) and k.lower() != "cwd"]
        for p in dict.fromkeys(p for p in paths if isinstance(p, str) and p):
            out.append((KINDS[kind], {"path": p, "cwd": cwd}))
    return out


class _Conn:
    """One harness process, spoken to over stdio as JSON-RPC lines."""

    def __init__(self, argv: list[str], env: dict, cwd: str):
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, env=env, cwd=cwd,
                                     encoding="utf-8", errors="replace")
        self.inbox: queue.Queue = queue.Queue()
        self.stderr: list[str] = []
        self._next = 0
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._drain, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                pass
        self.inbox.put(None)

    def _drain(self):
        for line in self.proc.stderr:
            self.stderr = (self.stderr + [line.rstrip()])[-20:]

    def send(self, method: str, params: dict | None = None, notify: bool = False):
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self._next += 1
            msg["id"] = self._next
        self.write(msg)
        return msg.get("id")

    def write(self, msg: dict) -> None:
        with self._lock:
            try:
                self.proc.stdin.write(json.dumps(msg) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                pass                    # it exited; the reader says so

    def next(self, timeout: float):
        """The next message, None once the process has exited, or raises Empty."""
        return self.inbox.get(timeout=timeout)

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


class AcpRunner(Runner):
    label = "acp"
    records_calls = True
    # Audit: every tool call the harness reports, as it starts. Scoping and
    # containment: see the module docstring.
    supports_audit = True
    supports_containment = False
    supports_capability_scoping = False
    # The model is a session setting, changed between turns.
    switches_model_in_conversation = True
    #: How long a cancelled turn has to end before the process is.
    cancel_wait_s = 30

    def __init__(self, config=None, observer=None):
        super().__init__(config, observer=observer)
        preset = PRESETS.get(str(self.config.get("agent") or "opencode"), {})
        self.preset_name = str(self.config.get("agent") or "opencode")
        self.command = list(self.config.get("command") or preset.get("command") or [])
        self.plugin_dir = preset.get("plugin_dir") if not self.config.get("command") else None
        self.extra_env = {**(preset.get("env") or {}), **(self.config.get("env") or {})}
        self.model = self.config.get("model")
        self.timeout = self.config.get("timeout", cfg.TURN_TIMEOUT_S)
        h = self.config.get("handover")
        self.handover = ({"at": int(h.get("at") or 100_000), "hard": int(h.get("hard") or 0)}
                         if isinstance(h, dict) and h.get("at") is not None else None)
        self.label = self.preset_name if not self.config.get("command") else "acp"
        self.scopes = scope.load()
        self._live: dict[str, threading.Event] = {}

    # --- what it offers ---------------------------------------------------------

    @classmethod
    def list_models(cls, config=None):
        """The models the harness offers a new session, asked of it once
        (the caller caches), plus any the config names."""
        config = config or {}
        extra = [{"id": m, "label": m} for m in config.get("models") or []]
        if config.get("models") and config.get("ask_models") is False:
            return extra
        try:
            r = cls(config)
            found = r._ask_models()
        except Exception:
            found = None
        if found is None:
            return extra or None
        seen = {m["id"] for m in found}
        return found + [m for m in extra if m["id"] not in seen]

    def _ask_models(self) -> list[dict] | None:
        if not self._binary():
            return None
        with tempfile.TemporaryDirectory() as d:
            conn = _Conn(self._argv(), self._env("", d), d)
            try:
                deadline = time.monotonic() + 60
                self._call(conn, "initialize", self._init_params(), deadline)
                res = self._call(conn, "session/new", {"cwd": d, "mcpServers": []}, deadline)
                opt = _model_option(res)
                if res.get("sessionId"):
                    conn.send("session/close", {"sessionId": res["sessionId"]})
                if not opt:
                    return None
                return [{"id": o.get("value"), "label": o.get("name") or o.get("value")}
                        for o in opt.get("options") or [] if o.get("value")]
            finally:
                conn.close()

    # --- the harness ----------------------------------------------------------------

    def read_quota(self):
        """ACP has no account limits in it, but agy's CLI can be asked beside it."""
        exe = self._binary()
        if not exe or os.path.basename(exe) != "agy":
            return None
        from . import quota
        return quota.run([exe, "usage", "--json"], env={**os.environ, **self.extra_env})

    def _binary(self) -> str | None:
        if not self.command:
            return None
        first = self.command[0]
        return first if os.path.isabs(first) and os.path.exists(first) else shutil.which(first)

    def _argv(self) -> list[str]:
        return [self._binary() or self.command[0], *self.command[1:]]

    def _env(self, agent: str, cwd: str) -> dict:
        env = dict(os.environ)
        env.update({k: str(v) for k, v in self.extra_env.items()})
        if agent:
            env.update({"ATEAM_AGENT": agent, "ATEAM_TEAM_DIR": str(self.team_dir)})
        if self.plugin_dir:
            env["OPENCODE_CONFIG_DIR"] = str(PLUGINS / self.plugin_dir)
            env["ATEAM_PYTHON_BIN"] = sys.executable
            env["PYTHONPATH"] = os.pathsep.join(
                p for p in (str(cfg.PROJECT_ROOT), env.get("PYTHONPATH", "")) if p)
            env["ATEAM_STRIP_KEYS"] = ",".join(KEYS)
        return env

    @staticmethod
    def _init_params() -> dict:
        return {"protocolVersion": PROTOCOL_VERSION,
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False},
                                       "terminal": False},
                "clientInfo": {"name": "a-team", "version": _version()}}

    def _spec(self, agent: str) -> tuple[dict, list[dict], list[str]]:
        roster = roster_lib.load(self.team_dir / "roster.json")
        spec = next((a for a in roster["agents"] if a["name"] == agent),
                    {"name": agent, "role": ""})
        spaces = list(dict.fromkeys([*roster.get("workspaces", []),
                                     *spec.get("workspaces", [])]))
        return spec, roster["agents"], spaces

    def _mcp_servers(self, agent: str) -> list[dict]:
        """The agent's MCP servers (ateam.bundle): the team's, and any the
        roster adds."""
        from . import bundle
        return bundle.render({"servers": bundle.team_servers(self.team_dir, agent, self.scopes)
                              + bundle.roster_servers(self.team_dir, agent)}, "acp")

    def _mount_signature(self, cwd: str, servers: list[dict]) -> str:
        """What a session was opened with: its directory and team servers."""
        slim = [{"name": s.get("name"), "command": s.get("command"), "args": s.get("args"),
                 "env": sorted((e["name"], e.get("value", "")) for e in s.get("env") or [])}
                for s in servers]
        payload = json.dumps({"cwd": cwd, "plugin_dir": self.plugin_dir, "servers": slim},
                             sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    def _watch(self, agent: str, state: dict, used) -> None:
        """Past "at", note that a handover is due and tell the agent; past
        "hard", cut the turn."""
        h = self.handover
        if not h or not isinstance(used, int) or state.get("writing_handover"):
            return
        # A conversation that began this turn from a handover starts at the
        # size of the brief, the handover and the mail; it has to grow before
        # handing over again, or one that starts past "at" hands over on every
        # turn. Only then: OpenCode may report the size first late in a turn
        # (seen: once, at 60,893), and a fresh conversation without a
        # handover that grows past "at" should hand over like any other.
        base = state.setdefault("base", used) if state.get("handed_in") else 0
        if used >= h["at"] and used >= 2 * base and not state.get("handover_due"):
            state["handover_due"] = used
            turn = steer.turn_of(self.team_dir, agent)
            if turn:
                steer.leave_note(self.team_dir, agent, turn.get("ts"), SOFT_NOTE.format(used=used))
        if h["hard"] and used >= h["hard"] and not state.get("cut"):
            state["handover_due"] = max(used, state.get("handover_due") or 0)
            state["cut"] = True

    def _read_context(self, agent: str, state: dict, conv: str) -> None:
        """How full the conversation is, step by step, from the a-team
        plugin (acp_context/<agent>.json): ACP's own report comes only at
        the end of a turn, too late to hand over or cut a long one."""
        path = Path(self.team_dir) / "acp_context" / f"{agent}.json"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return
        if mtime == state.get("ctx_mtime"):
            return
        state["ctx_mtime"] = mtime
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if doc.get("session") == conv and float(doc.get("ts") or 0) >= state["since"]:
            self._watch(agent, state, int(doc.get("used") or 0))

    def _write_handover(self, conn, agent, state, conv, cwd, usage) -> str:
        """Ask the agent, in its own conversation, for its handover. The
        context is already cached there, so this is one cheap step."""
        state["writing_handover"] = True
        got: list[str] = []
        rid = conn.send("session/prompt", {"sessionId": conv,
                                           "prompt": [{"type": "text", "text": HANDOVER_PROMPT}]})
        until = time.monotonic() + 300
        while time.monotonic() < until:
            try:
                m = conn.next(0.5)
            except queue.Empty:
                continue
            if m is None or (m.get("id") == rid and "method" not in m):
                break
            if "id" in m and m.get("method"):
                self._answer(conn, agent, state, m, cwd)
                continue
            u = (m.get("params") or {}).get("update") or {}
            kind = u.get("sessionUpdate")
            if kind == "agent_message_chunk" and (u.get("content") or {}).get("type") == "text":
                got.append(u["content"].get("text") or "")
            elif kind == "usage_update":            # so its cost is counted with the turn
                cost = u.get("cost") or {}
                if cost.get("amount") is not None and cost.get("currency", "USD") == "USD":
                    usage["cost"] = cost["amount"]
        # A provider's refusal is no handover: keep the conversation, try again.
        text = "".join(got)
        return "" if refusal_in(text, idle=True) else text.strip()

    def _hand_over(self, agent: str, conv: str, state: dict) -> bool:
        """Keep the handover for the agent's next conversation and retire
        this one. False, retiring nothing, when no handover was written and
        the turn was not cut: the next turn will try again."""
        text, used = (state.get("handover") or "").strip(), state["handover_due"]
        if not text and not state.get("cut"):
            return False
        if text:
            d = Path(self.team_dir) / HANDOVER_DIR
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{agent}.json").write_text(json.dumps({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "conversation": conv, "used": used,
                "text": text}), encoding="utf-8")
        self._retire(agent, conv, f"conversation {conv} reached {used:,} tokens; "
                                  + ("handed over" if text else "cut with no handover written"))
        try:
            self.observer.record_event("handover", agent=agent, conversation=conv, used=used,
                                       chars=len(text), cut=bool(state.get("cut")))
        except Exception:
            pass
        return bool(text)

    def _retire(self, agent: str, conv: str, why: str) -> None:
        print(f"    {agent}: {why}", flush=True)
        self.reset(agent)
        try:
            self.observer.record_event("session_retired", agent=agent, conversation=conv,
                                       reason=why)
        except Exception:
            pass

    def _call(self, conn: _Conn, method: str, params: dict, deadline: float, on_message=None):
        """Send a request and wait for its answer, handling what comes first."""
        rid = conn.send(method, params)
        while True:
            m = conn.next(max(0.1, deadline - time.monotonic()))
            if m is None:
                tail = " | ".join(conn.stderr[-3:])
                raise RuntimeError(f"the agent process exited{': ' + tail if tail else ''}")
            if m.get("id") == rid and "method" not in m:
                if "error" in m:
                    err = m["error"] if isinstance(m["error"], dict) else {"message": m["error"]}
                    data = err.get("data")
                    raise AcpError(f"{err.get('message') or 'error'}"
                                   + (f": {json.dumps(data, default=str)[:400]}" if data else ""))
                return m.get("result") or {}
            if on_message:
                on_message(m)
            elif "id" in m and m.get("method"):
                conn.write({"jsonrpc": "2.0", "id": m["id"],
                            "error": {"code": -32601, "message": "not now"}})

    # --- one turn ---------------------------------------------------------------------

    def _run(self, agent: str, message: str, cancel: threading.Event) -> str:
        t0 = time.monotonic()
        deadline = t0 + (self.timeout or 86400)
        spec, agents, spaces = self._spec(agent)
        model, _ = self.resolved_model(agent, spec.get("model") or self.model, None)
        cwd = spaces[0] if spaces else str(Path.cwd())
        texts, calls, usage = [], {}, {"turn": None, "used": None, "cost": None}
        state = {"session": None, "replaying": False, "toolless": [], "since": time.time()}
        conn = _Conn(self._argv(), self._env(agent, cwd), cwd)

        def on_message(m: dict) -> None:
            method, p = m.get("method", ""), m.get("params") or {}
            if "id" in m and method:
                self._answer(conn, agent, state, m, cwd)
            elif method == "session/update" and not state["replaying"]:
                self._update(agent, state, p.get("update") or {}, texts, calls, usage)

        try:
            init = self._call(conn, "initialize", self._init_params(), deadline, on_message)
            caps = (init.get("agentCapabilities") or {})
            session_caps = caps.get("sessionCapabilities") or {}
            servers = self._mcp_servers(agent)
            sig = self._mount_signature(cwd, servers)
            conv, fresh, res = self.conversation_id(agent), False, {}
            if conv and not _mount_matches(self.team_dir, conv, sig):
                # OpenCode resumed such a session without the team's tools,
                # whatever mcpServers the resume passed: the agent went deaf
                # and its replies stayed in its own transcript.
                self._retire(agent, conv, f"conversation {conv} began in another workspace "
                                          "or with other team servers; starting a new one")
                conv = None
                message = ("[Your workspace or team servers changed, so this is a new "
                           "conversation. Your memories are as you left them.]\n\n" + message)
            if conv:
                try:
                    if "resume" in session_caps:
                        res = self._call(conn, "session/resume", {"sessionId": conv, "cwd": cwd,
                                                                  "mcpServers": servers},
                                         deadline, on_message)
                    elif caps.get("loadSession"):
                        state["replaying"] = True       # the history is not this turn's
                        res = self._call(conn, "session/load", {"sessionId": conv, "cwd": cwd,
                                                                "mcpServers": servers},
                                         deadline, on_message)
                        state["replaying"] = False
                    else:
                        conv = None
                except AcpError as e:
                    state["replaying"] = False
                    print(f"    {agent}: session {conv} not resumed ({e}), starting a new one",
                          flush=True)
                    self.reset(agent)
                    conv = None
            if not conv:
                res = self._call(conn, "session/new", {"cwd": cwd, "mcpServers": servers},
                                 deadline, on_message)
                conv, fresh = res["sessionId"], True
                # Bound before the work is delivered (Runner.wake).
                self.remember_conversation(agent, conv)
                _mount_matches(self.team_dir, conv, sig)
            state["session"], state["fresh"] = conv, fresh
            err = self._set_model(conn, conv, res, model, deadline, on_message)
            if err:
                return err
            text = message
            if fresh:
                ho = _handover_for(self.team_dir, agent)
                if ho:
                    # Given once, to the conversation it starts; kept as
                    # <agent>.used.json for the record.
                    _handover_used(self.team_dir, agent, ho)
                    state["handed_in"] = True
                    message = (f"[Handover from your previous conversation, which reached "
                               f"{ho.get('used') or 0:,} tokens]\n{ho['text']}\n\n---\n\n" + message)
                text = (persona.brief(agent, agents, self.scopes.shared_dir())
                        + "\n\n---\n\n" + message)
            rid = conn.send("session/prompt", {"sessionId": conv,
                                               "prompt": [{"type": "text", "text": text}]})
            result, cancelled = None, False
            while result is None:
                if self.handover:
                    self._read_context(agent, state, conv)
                if (cancel.is_set() or time.monotonic() > deadline or state.get("cut")) \
                        and not cancelled:
                    cancelled = True
                    conn.send("session/cancel", {"sessionId": conv}, notify=True)
                    deadline = time.monotonic() + self.cancel_wait_s
                try:
                    m = conn.next(0.5)
                except queue.Empty:
                    if cancelled and time.monotonic() > deadline:
                        break
                    continue
                if m is None:
                    tail = " | ".join(conn.stderr[-3:])
                    return f"[error: {self.label} exited mid-turn{': ' + tail if tail else ''}]"
                if m.get("id") == rid and "method" not in m:
                    if "error" in m:
                        e = m["error"] if isinstance(m["error"], dict) else {"message": m["error"]}
                        return f"[error: {self.label}: {e.get('message') or e}]"
                    result = m.get("result") or {}
                else:
                    on_message(m)
            if self.handover:
                self._read_context(agent, state, conv)      # the step that ended the turn
            refused = self._refused(model, texts, calls)
            if state.get("handover_due") and not cancel.is_set() and not refused:
                state["handover"] = self._write_handover(conn, agent, state, conv, cwd, usage)
        except AcpError as e:
            return f"[error: {self.label}: {e}]"
        except RuntimeError as e:
            return f"[error: {self.label}: {e}]"
        except queue.Empty:
            return f"[error: {self.label} did not answer within {self.timeout:.0f}s]"
        finally:
            conn.close()

        stop = (result or {}).get("stopReason")
        usage["turn"] = (result or {}).get("usage")
        self._finish_turn(result)
        self._record(agent, conv, model, t0, usage)
        if cancel.is_set():
            return "[error: turn cancelled]"
        if refused:
            return f"[error: {self.label}: {refused}]"
        handed = self._hand_over(agent, conv, state) if state.get("handover_due") else False
        if state.get("cut"):
            # Not a word with_retry waits out: the mail goes back, and the
            # next turn picks it up in the fresh conversation.
            return (f"[error: {self.label}: the conversation reached {state['handover_due']:,} "
                    f"tokens, so this turn was cut" + (" and handed over; the next turn carries on "
                    "in a new conversation]" if handed else "]"))
        if result is None or stop == "cancelled":
            # Not the word with_retry waits out: this turn had its time,
            # unless it spent it being refused for capacity.
            return f"[error: the turn ran past {self.timeout:.0f}s{capacity_note(conn.stderr)}]"
        if stop == "refusal":
            return f"[error: {self.label}: the model refused to continue]"
        if state["toolless"]:
            # Not a word with_retry waits out, and not one that reads as
            # capacity: the mail is requeued and the next turn starts fresh.
            self._retire(agent, conv, f"conversation {conv} had lost the team's tools "
                                      f"({', '.join(state['toolless'])}); starting a new one")
            return (f"[error: {self.label}: conversation {conv} had lost the team's tools; "
                    "it is retired and the next turn starts a new one]")
        return "".join(texts).strip()

    def _refused(self, model: str | None, texts: list[str], calls: dict) -> str | None:
        from . import pools
        cfg = pools.config(self.team_dir) if self.team_dir else {}
        return refusal_in("".join(texts), [p for n in pools.of(cfg, model) for p in cfg[n]["out_patterns"]],
                          idle=not calls)

    def _set_model(self, conn, conv, res, model, deadline, on_message) -> str | None:
        """Put the session on `model` if it is not on it. An error to return,
        or None."""
        if not model:
            return None
        opt = _model_option(res)
        if opt is None:
            return None                 # the harness does not say; its own default runs
        if opt.get("currentValue") == model:
            return None
        values = [o.get("value") for o in opt.get("options") or []]
        if values and model not in values:
            return (f"[error: {self.label} does not offer the model {model!r} "
                    f"(model not found); `python -m ateam.models available` lists what it does]")
        try:
            self._call(conn, "session/set_config_option",
                       {"sessionId": conv, "configId": opt.get("id") or "model", "value": model},
                       deadline, on_message)
        except AcpError as e:
            return f"[error: {self.label} would not switch to {model!r}: {e}]"
        return None

    def _answer(self, conn: _Conn, agent: str, state: dict, m: dict, cwd: str) -> None:
        """A request from the harness. Nobody is there to ask: a permission
        request is answered from the team's policy, anything else declined."""
        method, p = m.get("method"), m.get("params") or {}
        if method == "session/request_permission":
            call = p.get("toolCall") or {}
            prior = state.get("calls", {}).get(call.get("toolCallId"), {})
            named = str(call.get("name") or prior.get("original") or call.get("title") or "")
            raw = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
            args = {**prior.get("raw", {}), **raw}
            tool = unwrapped(named, args)[0]
            args.setdefault("cwd", cwd)
            seen = {**(prior.get("call") or {}), **{k: v for k, v in call.items() if v}}
            refusal = next((r for t, a in policy_calls(named, str(seen.get("kind") or ""), args, seen, cwd)
                            if (r := check(agent, t, a, self.team_dir))), None)
            options = p.get("options") or []
            want = ("reject_once", "reject_always") if refusal else ("allow_once", "allow_always")
            pick = next((o for k in want for o in options if o.get("kind") == k), None)
            outcome = ({"outcome": "selected", "optionId": pick["optionId"]} if pick
                       else {"outcome": "cancelled"})
            if refusal:
                print(f"    {agent}: refused {tool}: {refusal[:200]}", flush=True)
            conn.write({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": outcome}})
            return
        conn.write({"jsonrpc": "2.0", "id": m["id"],
                    "error": {"code": -32601, "message": f"{method} is not available here"}})

    def _update(self, agent, state, u: dict, texts, calls, usage) -> None:
        kind = u.get("sessionUpdate")
        if kind == "agent_message_chunk":
            c = u.get("content") or {}
            if c.get("type") == "text":
                texts.append(c.get("text") or "")
        elif kind == "tool_call":
            tid = u.get("toolCallId")
            raw = u.get("rawInput") if isinstance(u.get("rawInput"), dict) else {}
            original = str(u.get("name") or u.get("title") or "tool")
            name, args = unwrapped(original, raw)
            calls[tid] = {"tool": name, "original": original, "raw": raw,
                          "args": args, "t0": time.monotonic(), "audited": False,
                          "call": {k: u.get(k) for k in ("kind", "locations", "content", "title") if u.get(k)}}
            state.setdefault("calls", {})[tid] = calls[tid]
        elif kind == "tool_call_update":
            c = calls.get(u.get("toolCallId"))
            if c is None:
                return
            if isinstance(u.get("rawInput"), dict) and u["rawInput"]:
                c["raw"] = {**c["raw"], **u["rawInput"]}
                c["tool"], c["args"] = unwrapped(c["original"], c["raw"])
            c["call"].update({k: u[k] for k in ("kind", "locations") if u.get(k)})
            # Audited once it runs: a pending call's arguments may still be
            # on their way (OpenCode sends a command with the next update).
            if not c["audited"] and u.get("status") == "in_progress":
                self._audit(agent, c)
            if u.get("status") in ("completed", "failed"):
                self._finished(agent, state, c, u)
        elif kind == "usage_update":
            usage["used"] = u.get("used")
            self._watch(agent, state, usage["used"])
            cost = u.get("cost") or {}
            if cost.get("amount") is not None and cost.get("currency", "USD") == "USD":
                usage["cost"] = cost["amount"]

    def _audit(self, agent: str, c: dict) -> None:
        c["audited"] = True
        hook_pre_tool_use.audit(agent, c["tool"], c["args"])

    def _finished(self, agent, state, c: dict, u: dict) -> None:
        if not c["audited"]:
            self._audit(agent, c)
        out = "".join(((x.get("content") or {}).get("text") or "")
                      for x in u.get("content") or [] if isinstance(x, dict))
        if not out and u.get("rawOutput") is not None:
            out = json.dumps(u["rawOutput"], default=str)
        failed = u.get("status") == "failed"
        if failed and "unavailable tool" in out.lower() and c.get("original", "").startswith("ateam_") \
                and c["tool"] not in state["toolless"]:
            state["toolless"].append(c["tool"])     # OpenCode: "tried to call unavailable tool"
        try:
            self.observer.record_tool_call(
                agent=agent, conversation=state["session"] or "", tool=c["tool"], args=c["args"],
                result=None if failed else out[:4000], error=out[:4000] if failed else None,
                duration_s=max(0.0, time.monotonic() - c["t0"]))
        except Exception:
            pass                        # accounting must never break a turn
        steer.count_call(self.team_dir, agent, c["tool"], c["args"])

    def _finish_turn(self, result: dict | None) -> None:
        """The harness's answer to a prompt, for a subclass to look at."""

    def _record(self, agent: str, conv: str, model: str | None, t0: float, usage: dict) -> None:
        u = usage["turn"] or {}
        cost = None
        if usage["cost"] is not None:
            # The harness reports the session's running total.
            cost = _cost_delta(self.team_dir, conv, usage["cost"])
        cached = u.get("cachedReadTokens")
        try:
            self.observer.record_turn(
                agent=agent, conversation=conv, duration_s=time.monotonic() - t0,
                input_tokens=u.get("inputTokens"), output_tokens=u.get("outputTokens"),
                cache_read_tokens=cached, total_tokens=u.get("totalTokens"),
                model=model, context_tokens=usage["used"], cost_usd=cost, **self.meta_for(agent))
        except Exception:
            pass                        # accounting must never break a turn

    def wake(self, agent: str, message: str) -> str:
        t0 = time.monotonic()
        if not self._binary():
            out = (f"[error: {agent} cannot start: {self.command[0] if self.command else 'the agent'} "
                   f"is not installed, or set \"command\" in the runner config]")
        else:
            cancel = self._live.setdefault(agent, threading.Event())
            cancel.clear()

            def announce(attempt, delay, err):
                print(f"    {agent}: provider unavailable, retrying in {delay:.0f}s "
                      f"(attempt {attempt})", flush=True)
            try:
                out = with_retry(lambda: self._run(agent, message, cancel), on_wait=announce,
                                 on_capacity=lambda err: self.cool_down(agent, err))
            except Exception as e:
                out = f"[error: {agent} failed: {type(e).__name__}: {e}]"
            finally:
                self._live.pop(agent, None)
        if out.startswith("[error:"):
            try:
                self.observer.record_failure(agent, self.conversation_id(agent) or "", out,
                                             duration_s=time.monotonic() - t0)
            except Exception:
                pass
        return out

    def cancel(self, handle: dict) -> None:
        """Cancel the turn where it runs (session/cancel)."""
        super().cancel(handle)
        live = self._live.get(handle.get("agent") or "")
        if live:
            live.set()


def _model_option(res: dict) -> dict | None:
    """The session's model setting, from a session/new, /resume or /load
    answer: a config option of category "model", or the older "models"."""
    for o in res.get("configOptions") or []:
        if isinstance(o, dict) and (o.get("category") == "model" or o.get("id") == "model"):
            return o
    m = res.get("models")
    if isinstance(m, dict) and m.get("availableModels"):
        return {"id": "model", "currentValue": m.get("currentModelId"),
                "options": [{"value": x.get("modelId"), "name": x.get("name")}
                            for x in m["availableModels"]]}
    return None


def _handover_for(team_dir, agent: str) -> dict | None:
    """The handover waiting for the agent's next conversation, if any."""
    try:
        doc = json.loads((Path(team_dir) / HANDOVER_DIR / f"{agent}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get("text") else None


def _handover_used(team_dir, agent: str, ho: dict) -> None:
    """The handover has been given to the conversation it starts."""
    d = Path(team_dir) / HANDOVER_DIR
    try:
        (d / f"{agent}.json").replace(d / f"{agent}.used.json")
    except OSError:
        pass


def _mount_matches(team_dir, conv: str, sig: str) -> bool:
    """Whether `conv` was opened with this signature (kept in
    <team_dir>/acp_mounts.json). One opened before signatures were kept is
    taken as it is: a session that did lose its tools is caught when a team
    tool call fails."""
    path = Path(team_dir) / "acp_mounts.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc = doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        doc = {}
    if conv in doc:
        return doc[conv] == sig
    doc[conv] = sig
    try:
        path.write_text(json.dumps(doc), encoding="utf-8")
    except OSError:
        pass
    return True


def _cost_delta(team_dir, conv: str, total: float) -> float | None:
    """This turn's cost, from the session's running total and the last one
    seen (kept in <team_dir>/acp_costs.json, so a restart does not lose it)."""
    path = Path(team_dir) / "acp_costs.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc = doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        doc = {}
    before = doc.get(conv)
    doc[conv] = total
    try:
        path.write_text(json.dumps(doc), encoding="utf-8")
    except OSError:
        pass
    if before is None or total < before:
        return None if before is not None else total
    return round(total - before, 6)


def check(agent: str, tool: str, args: dict, team_dir=None) -> str | None:
    """The team's policy on one call, in a-team's names for it."""
    tool = team_tool(tool)
    refusal = policy.check_tool_policy(agent, tool, args or {},
                                       team_dir=team_dir or os.environ.get("ATEAM_TEAM_DIR"))
    if refusal:
        hook_pre_tool_use.audit(agent, tool, args or {}, refusal)
    return refusal


def _version() -> str:
    from . import __version__
    return __version__


def main(argv=None) -> int:
    """`python -m ateam.runner_acp check`: the policy, for a harness plugin.
    Reads {"agent", "tool", "args", "cwd"} on stdin; exits 2 with the refusal
    on stdout, or 0. `... notes`: the notes due to the agent now, if any."""
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["notes"]:
        # After each call: what the agent should see now (ateam.steer), once.
        # Team tools already carry these; this reaches an agent working in
        # bash and files for many steps.
        agent, team_dir = os.environ.get("ATEAM_AGENT"), os.environ.get("ATEAM_TEAM_DIR")
        if agent and team_dir:
            text = steer.take_notes(team_dir, agent)
            if text:
                print(text)
        return 0
    if argv[:1] != ["check"]:
        print(__doc__.split("\n\n")[0])
        return 1
    try:
        doc = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    args = dict(doc.get("args") or {})
    if doc.get("cwd"):
        args.setdefault("cwd", doc["cwd"])
    agent = str(doc.get("agent") or os.environ.get("ATEAM_AGENT") or "")
    refusal = check(agent, str(doc.get("tool") or ""), args)
    # Held here, where the reason reaches the model, and not on a permission
    # request (_answer), whose refusal carries none.
    refusal = refusal or triggers.hold(os.environ.get("ATEAM_TEAM_DIR"), agent,
                                       team_tool(str(doc.get("tool") or "")), args)
    if refusal:
        print(refusal)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
