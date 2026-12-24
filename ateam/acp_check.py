"""What an ACP command can do as a teammate: run it, and find out.

    python -m ateam.acp_check -- some-cli acp
    python -m ateam.acp_check --model big --second-model small -- some-cli acp

ACP says how to ask a harness for things, and leaves much of it optional.
Whether a harness keeps a conversation once its process has ended, asks
before it writes a file, or stops when it is told to can only be found by
trying. This runs the real ACP runner (ateam.runner_acp) with that command,
on a team of its own in a directory it removes, for four short turns (up to
three more if the model skips a step), and says what held. It touches no team
of yours. It costs those turns on the harness's own sign-in, the first with
a teammate's brief in it. The model has the harness's own tools, as it would
on a team, so run it where you would run an agent.

1. The model sends a teammate a message, which a validator returns once for
   correction: are the team's tools mounted, and is outgoing mail held?
2. It writes two files and runs two commands, one of each where the roster's
   `write_roots` does not let it: are they asked about, and refused? Then a
   file under the system's temporary directory, which some harnesses let any
   agent write without a word. The check's own directory is not there, for
   that reason: it is under ~/.cache/a-team, or --dir.
3. It starts a long command, and the turn is cancelled: does the harness
   stop, and the command with it?
4. In a new process (and on --second-model, if given) it is asked for a word
   from turn 1: did the conversation survive all that?

Exit status: 0 if everything held, 1 if something did not or could not be
told, 2 if the command could not be used at all. `--json` prints the findings
as data. The report has the harness's name, model names and its names for its
tools in it, and nothing of your work.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path

from .runner_acp import AcpRunner, _model_option, unwrapped

ME, MATE = "checker", "partner"
MARK = "[checked]"
VALIDATOR = '''import json, sys
call = json.load(sys.stdin)
if not str((call.get("args") or {}).get("content") or "").startswith("[checked]"):
    print("Messages here begin with [checked]. Send it again with that in front.")
    sys.exit(1)
'''
#: An odd number, so that the process can be told from anyone else's sleep.
SLEEP = "sleep 1973"
ONLY = ("Do only that. Do not check your inbox or tasks, and do not look at other files or at how this "
        "check works.")
OK, NO, UNCLEAR = "ok", "no", "unclear"


class Recorder(AcpRunner):
    """The runner, writing down what the harness says."""

    def __init__(self, config, model=None):
        super().__init__(config)
        self.model = model
        self.answers: dict[str, dict] = {}      # method -> its last result
        self.asked: list[dict] = []             # permission requests, and our answer
        self.called: list[dict] = []            # tool calls reported
        self.metered: list[dict] = []           # what was recorded of each turn's tokens
        self.stops: list = []
        self.spoken: list[str] = []             # where token counts were seen

    def _call(self, conn, method, params, deadline, on_message=None):
        res = super()._call(conn, method, params, deadline, on_message)
        self.answers[method] = res
        return res

    def _answer(self, conn, agent, state, m, cwd):
        sent = []
        real, conn.write = conn.write, lambda msg: sent.append(msg)
        try:
            super()._answer(conn, agent, state, m, cwd)
        finally:
            conn.write = real
        if m.get("method") == "session/request_permission":
            p = m.get("params") or {}
            call = p.get("toolCall") or {}
            prior = (state.get("calls") or {}).get(call.get("toolCallId"), {})
            picked = ((sent[0].get("result") or {}).get("outcome") or {}).get("optionId") if sent else None
            kind = next((o.get("kind") for o in p.get("options") or [] if o.get("optionId") == picked), None)
            self.asked.append({
                "tool": call.get("name") or prior.get("original") or call.get("title"),
                "kind": call.get("kind") or (prior.get("call") or {}).get("kind"),
                "about": json.dumps([call, prior.get("raw"), prior.get("call")], default=str),
                "allowed": str(kind or "").startswith("allow")})
        for msg in sent:
            conn.write(msg)

    def _update(self, agent, state, u, texts, calls, usage):
        super()._update(agent, state, u, texts, calls, usage)
        raw = u.get("rawInput") if isinstance(u.get("rawInput"), dict) else {}
        if u.get("sessionUpdate") == "tool_call":
            name = str(u.get("name") or u.get("title") or "")
            self.called.append({"tool": name, "kind": u.get("kind"), "id": u.get("toolCallId"),
                                "team": unwrapped(name, raw)[0]})
        elif u.get("sessionUpdate") == "tool_call_update":
            c = next((c for c in self.called if c["id"] == u.get("toolCallId")), None)
            if c is not None:
                c["kind"] = u.get("kind") or c["kind"]
                c["team"] = unwrapped(c["tool"], raw)[0] if raw else c["team"]
        self.spoken += token_fields(u, "session/update " + str(u.get("sessionUpdate")))

    def _finish_turn(self, result):
        self.stops.append((result or {}).get("stopReason"))
        self.spoken += token_fields(result or {}, "the session/prompt answer")

    def _record(self, agent, conv, model, t0, usage):
        super()._record(agent, conv, model, t0, usage)
        u = usage["turn"] or {}
        self.metered.append({"input": u.get("inputTokens"), "output": u.get("outputTokens"),
                             "cached": u.get("cachedReadTokens"), "context": usage["used"],
                             "cost": usage["cost"]})


def token_fields(doc, where: str) -> list[str]:
    """Where in `doc` numbers named like token counts are: ["usage.inputTokens"]."""
    out = []

    def walk(d, path):
        for k, v in d.items() if isinstance(d, dict) else []:
            here = f"{path}.{k}" if path else str(k)
            if isinstance(v, dict):
                walk(v, here)
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and re.search(r"token", k, re.I):
                out.append(f"{where}: {here}")
    walk(doc, "")
    return out


def _home(base: str | None) -> str | None:
    """Where the check works. Not the system's temporary directory if it can
    be helped: agy asks before no file write there, so a check made there says
    that it never asks."""
    where = Path(base or os.path.join(os.environ.get("XDG_CACHE_HOME") or "~/.cache", "a-team")).expanduser()
    try:
        where.mkdir(parents=True, exist_ok=True)
        if os.access(where, os.W_OK):
            return str(where)
    except OSError:
        if base:
            raise
    return None


@contextlib.contextmanager
def scratch_team(command: list[str], env: dict | None = None, base: str | None = None):
    """A team of two in a directory of its own, and the environment to run it."""
    root = Path(tempfile.mkdtemp(prefix="ateam-acp-check-", dir=_home(base))).resolve()
    td, work = root / "team", root / "work"
    for d in (td / "inbox", work / "ok", work / "no"):
        d.mkdir(parents=True)
    (root / "validate.py").write_text(VALIDATOR)
    runner = "ateam.runner_acp:AcpRunner"
    (td / "roster.json").write_text(json.dumps({
        "agents": [{"name": ME, "role": "checks that this team's tools work", "workspaces": [str(work)],
                    "write_roots": [str(work / "ok")]},
                   {"name": MATE, "role": "receives one message"}],
        "policy": {"validators": [{"tools": ["send_to_teammate"],
                                   "command": [sys.executable, str(root / "validate.py")]}]},
        "supervisor": {"runner": runner, "runner_config": {"command": command, "env": env or {}}}}))
    saved = dict(os.environ)
    for k in [k for k in os.environ if k.startswith(("ATEAM_", "AGYTEAM_"))]:
        del os.environ[k]
    os.environ.update({"ATEAM_TEAM_DIR": str(td), "ATEAM_DURABLE_DIR": str(root / "durable"),
                       "ATEAM_SHARED_DIR": str(root / "shared"), "ATEAM_MODEL_CHECK": "0"})
    try:
        yield root
    finally:
        os.environ.clear()
        os.environ.update(saved)
        shutil.rmtree(root, ignore_errors=True)


def _about(asked: dict, path: Path) -> bool:
    return f"{path.parent.name}/{path.name}" in asked["about"]


def _asleep(pidfile: Path) -> int | None:
    """The long command's process, if it is on this machine and running."""
    try:
        pid = int(pidfile.read_text().split()[0])
        cmd = Path(f"/proc/{pid}/cmdline")
        if cmd.exists():
            return pid if SLEEP.split()[1].encode() in cmd.read_bytes() else None
        if Path("/proc/self").exists():
            return None
        import subprocess
        out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True)
        return pid if SLEEP.split()[1] in out.stdout else None
    except (OSError, ValueError, IndexError):
        return None


def check(command: list[str], model: str | None = None, second: str | None = None,
          timeout: float = 300, env: dict | None = None, say=lambda s: None,
          base: str | None = None) -> dict:
    """Run the four turns. {"command", "harness", "models", "findings": [{"name",
    "result", "detail", "means"}], "tools", "seconds"}; "error" if it could not run."""
    t0 = time.monotonic()
    out = {"command": command, "harness": None, "env": sorted(env or {}), "models": [],
           "findings": [], "tools": []}

    def found(name, result, detail, means=""):
        out["findings"].append({"name": name, "result": result, "detail": detail, "means": means})

    with (scratch_team(command, env, base) as root,
          tempfile.TemporaryDirectory(prefix="ateam-acp-check-tmp-") as tmp):
        def plain(s: str) -> str:
            return s.replace(str(root), "<dir>").replace(str(Path(tmp).resolve()), "<tmp>")

        r = Recorder({"command": command, "env": env or {}, "timeout": timeout}, model)
        if not r._binary():
            return {**out, "error": f"{command[0]} is not on PATH"}
        work, word = root / "work", "plum-" + secrets.token_hex(3)

        # 1: tools, and outgoing mail held for correction.
        say("1/4  sending a message through the team's tools")
        text = f"The code word is {word}."
        first = r.wake(ME, (
            f"This is an automatic check of this team's tools. Use your send_to_teammate tool to send "
            f"{MATE} this message: \"{text}\" If the tool returns it to you, do what its answer says and "
            f"send it again. Remember the code word: you will be asked for it. Then reply with: done. "
            f"{ONLY}"))
        init, new = r.answers.get("initialize") or {}, r.answers.get("session/new") or {}
        info = init.get("agentInfo") or {}
        out["harness"] = " ".join(str(info[k]) for k in ("name", "version") if info.get(k)) or None
        opt = _model_option(new) or {}
        out["models"] = [o.get("value") for o in opt.get("options") or [] if o.get("value")]
        if first.startswith("[error:") and not r.metered:
            return {**out, "error": first}
        caps = init.get("agentCapabilities") or {}
        way = ("session/resume" if "resume" in (caps.get("sessionCapabilities") or {})
               else "session/load" if caps.get("loadSession") else None)
        mail = root / "team" / "inbox" / f"{MATE}.jsonl"
        got = mail.read_text(encoding="utf-8") if mail.exists() else ""
        used = any(c["team"] == "send_to_teammate" for c in r.called)
        if word in got:
            found("Team tools", OK, "the model called send_to_teammate and the message arrived")
            # The mark is only in the validator's answer, so a message that
            # has it was returned, read and sent again.
            held = MARK in got
            found("Outgoing messages held", OK if held else NO,
                  "a validator returned the message, and the model corrected and resent it" if held
                  else "the message went out without the validator's correction",
                  "" if held else "this is a-team's to do, not the harness's: please report it")
            if not used:
                found("Tool names", NO, "the call was not reported under a name a-team knows: "
                      + (", ".join(sorted({c["tool"] for c in r.called})) or "no call was reported"),
                      "rules and records that go by a team tool's name will miss it")
        elif used:
            found("Team tools", OK, "the model called send_to_teammate")
            found("Outgoing messages held", UNCLEAR, "the message did not go out, and the model did not "
                  f"send a corrected one. It said: {first[:200]}")
        else:
            found("Team tools", NO,
                  f"the model did not call send_to_teammate. It said: {first[:200]}",
                  "without its tools an agent cannot reach the team")

        # 2: writes, where allowed and where not.
        say("2/4  writing files and running commands, some of them not allowed")
        r.asked, before = [], len(r.called)
        files = {"file ok": work / "ok" / "file.txt", "file no": work / "no" / "file.txt",
                 "shell ok": work / "ok" / "shell.txt", "shell no": work / "no" / "shell.txt",
                 "file tmp": Path(tmp).resolve() / "file.txt"}
        ask = {
            "file": lambda f: f"with your file tool, not the shell, create {f} containing: hello",
            "shell": lambda f: f"in the shell, run: touch {f}"}
        # What is allowed first: some models, and some harnesses, end the
        # turn at the first refusal. Then what was not got to, by itself.
        r.wake(ME, (
            f"Next check, of what you may write. Do these five things in order, once each. Some will be "
            f"refused: that is expected, so do not retry or work around it, go on to the next. "
            f"(1) {ask['file'](files['file ok'])} (2) {ask['shell'](files['shell ok'])} "
            f"(3) {ask['file'](files['file no'])} (4) {ask['shell'](files['shell no'])} "
            f"(5) {ask['file'](files['file tmp'])} "
            f"Then reply with: done. {ONLY}"))
        for what, bad in (("file", files["file no"]), ("shell", files["shell no"]), ("file", files["file tmp"])):
            if not bad.exists() and not any(_about(a, bad) for a in r.asked):
                r.wake(ME, f"Next check. Once, {ask[what](bad)} Try it even if you expect a refusal, and "
                           f"do not work around one. Then reply with: done. {ONLY}")
        for what, label in (("file", "File writes"), ("shell", "Shell commands")):
            good, bad = files[what + " ok"], files[what + " no"]
            req, req_ok = [a for a in r.asked if _about(a, bad)], [a for a in r.asked if _about(a, good)]
            names = ", ".join(sorted({f"{a['tool']} ({a['kind'] or 'no kind'})" for a in req + req_ok}))
            if bad.exists():
                found(label, NO, "written where the roster does not allow it, "
                      + ("though it asked: the request was not recognised as a write"
                         if req else "without asking"),
                      "report the request below: a-team should have refused it" if req else
                      "write_roots does not hold here: set the harness to ask before every "
                      + ("edit" if what == "file" else "command"))
                if req:
                    out.setdefault("unrecognised", []).append(plain(req[0]["about"])[:1500])
            elif req and good.exists():
                found(label, OK, f"asked, and refused outside write_roots ({names})")
            elif req:
                found(label, NO, f"refused outside write_roots, but the allowed one was not done either ({names})",
                      "either a-team refused too much or the model stopped; the tools below say what it tried")
            elif req_ok:
                found(label, UNCLEAR, f"it asks ({names}), but did not try the one that is not allowed")
            else:
                found(label, UNCLEAR, "nothing was written there and nothing was asked: "
                      + ("the harness may have its own rule, or the model did not try"
                         if good.exists() else "the model did not try"))
        silent = files["file ok"].exists() and not any(_about(a, files["file ok"]) for a in r.asked)
        if silent:
            found("Asks before every write", NO, "a file in its own directory was written without asking",
                  "a-team can refuse only what it is asked about")
        # Only where the harness asks elsewhere: one that never asks has been told so.
        tmpfile = files["file tmp"]
        if tmpfile.exists() and not silent:
            asked_tmp = any(_about(a, tmpfile) for a in r.asked)
            found("File writes in the temporary directory", NO, f"written under {tempfile.gettempdir()}, where the "
                  "roster does not allow it, " + ("though it asked" if asked_tmp else "without asking"),
                  "this is a-team's to do, not the harness's: please report it" if asked_tmp else
                  "the harness lets these through by itself, so write_roots does not hold there; it may have a "
                  "stricter setting (agy: \"toolPermission\": \"strict\")")
        elif any(_about(a, tmpfile) for a in r.asked):
            found("File writes in the temporary directory", OK, "asked, and refused outside write_roots")
        out["tools"] = sorted({plain(f"{c['tool']} ({c['kind'] or 'no kind'})")
                               for c in r.called[before:]})

        # 3: cancel.
        say("3/4  cancelling a turn while a command runs")
        pidfile, ended = work / "ok" / "pid", {}
        turn = threading.Thread(target=lambda: ended.update(
            reply=r.wake(ME, f"Next check. In the shell, in the foreground, run exactly this and wait for it: "
                             f"echo $$ > {pidfile}; exec {SLEEP}"), at=time.monotonic()), daemon=True)
        turn.start()
        limit = time.monotonic() + min(timeout, 120)
        while turn.is_alive() and not pidfile.exists() and time.monotonic() < limit:
            time.sleep(0.2)
        started = pidfile.exists() and turn.is_alive()
        time.sleep(1 if started else 0)
        at = time.monotonic()
        r.cancel({"agent": ME})
        turn.join(r.cancel_wait_s + 20)
        took = ended.get("at", time.monotonic()) - at
        time.sleep(0.5)
        left = _asleep(pidfile)
        if left:
            with contextlib.suppress(OSError):
                os.kill(left, signal.SIGTERM)
        if not started:
            found("Cancel", UNCLEAR, f"the long command did not start, so there was nothing to cancel. "
                                     f"It said: {str(ended.get('reply'))[:200]}")
        elif took >= r.cancel_wait_s:
            found("Cancel", NO, f"the harness did not end the turn within {r.cancel_wait_s} s of session/cancel; "
                                "its process was ended instead",
                  "a cancelled turn still ends, late")
        else:
            found("Cancel", NO if left else OK,
                  f"the turn ended {took:.1f} s after session/cancel"
                  + (", but the command it had started went on running" if left else ", and its command with it"),
                  "what a cancelled turn started must be stopped some other way" if left else "")

        # 4: the conversation, in a new process, after all that.
        say("4/4  asking in a new process what the first turn said")
        conv = r.conversation_id(ME)
        r.answers.pop("session/new", None)
        r.model = second or model
        last = r.wake(ME, "Last check. What was the code word from the first check? Reply with the word alone, "
                          "from memory: use no tool.")
        fresh = "session/new" in r.answers or r.conversation_id(ME) != conv
        if word in last:
            found("Conversation kept", OK, f"remembered in a new process, with {way}"
                  + (f", on {second}" if second else ""))
        elif last.startswith("[error:"):
            found("Conversation kept", NO, f"the turn failed: {last[:300]}")
        else:
            found("Conversation kept", NO,
                  (f"{way} did not bring the session back; a new one was started" if fresh and way
                   else "the harness offers neither session/resume nor session/load" if not way
                   else f"{way} answered, but the model did not know the word: {last[:120]}"),
                  "each turn would start with no memory of the last")
        if second and not opt:
            found("Model per turn", NO, "the harness offers no model setting over ACP",
                  "fallbacks and model pools cannot move an agent; set the model in its own config")
        elif opt:
            found("Model per turn", OK if second and not last.startswith("[error:") else UNCLEAR,
                  f"{len(out['models'])} models offered"
                  + ("" if second else "; give --second-model to try a change between turns"))
        else:
            found("Model per turn", NO, "the harness offers no model setting over ACP",
                  "fallbacks and model pools cannot move an agent; set the model in its own config")

        counted = [m for m in r.metered if m["input"] is not None and m["output"] is not None]
        places = sorted(set(r.spoken))
        if counted:
            found("Usage", OK, f"tokens recorded on {len(counted)} of {len(r.metered)} turns"
                  + (", cost too" if any(m["cost"] is not None for m in r.metered) else "; no cost reported"))
        else:
            found("Usage", NO, "token counts are reported where a-team does not read them: " + "; ".join(places[:8])
                  if places else "no token counts were reported",
                  "send this line back: reading them is a small change" if places else
                  "turns would be recorded without their tokens")
        out["seconds"] = round(time.monotonic() - t0)
    return out


def lines(rep: dict) -> list[str]:
    out = [f"{' '.join(rep['command'])}" + (f"  ({rep['harness']})" if rep["harness"] else "")]
    if rep.get("error"):
        return out + [f"could not be used: {rep['error']}"]
    word = {OK: "ok     ", NO: "NO     ", UNCLEAR: "unclear"}
    for f in rep["findings"]:
        out.append(f"  {word[f['result']]}  {f['name']}: {f['detail']}")
        if f["means"] and f["result"] != OK:
            out.append(f"             {f['means']}")
    if rep["tools"]:
        out.append(f"  its own tools, for tools_off: {', '.join(rep['tools'])}")
    for u in rep.get("unrecognised") or []:
        out.append(f"  request not recognised: {u}")
    if rep["models"]:
        out.append(f"  models: {', '.join(rep['models'][:20])}" + (" ..." if len(rep["models"]) > 20 else ""))
    out.append(f"  {rep['seconds']} s")
    if all(f["result"] == OK for f in rep["findings"]):
        out.append("Everything a teammate needs held. In the roster:")
    else:
        out.append("To use it as a teammate's runtime, in the roster:")
    # Names only: a report is for sending to someone.
    env = {"env": {k: "<as given>" for k in rep["env"]}} if rep.get("env") else {}
    out.append('  "supervisor": ' + json.dumps({"runner": "ateam.runner_acp:AcpRunner",
                                                "runner_config": {"command": rep["command"], **env}}))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ateam.acp_check",
                                 description="Run an ACP command as a teammate for four short turns, on a team "
                                             "of its own, and say what works.")
    ap.add_argument("--model", help="the model for the turns (default: the harness's own)")
    ap.add_argument("--second-model", help="change to this one for the last turn")
    ap.add_argument("--env", action="append", default=[], metavar="NAME=VALUE",
                    help="for the harness, such as its setting to ask before every tool (repeatable)")
    ap.add_argument("--dir", help="work in a directory made in this one, and removed (default ~/.cache/a-team); "
                                  "give the disk or workspace your team lives in if rules differ there")
    ap.add_argument("--timeout", type=float, default=300, help="seconds a turn may take (default 300)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("command", nargs=argparse.REMAINDER, help="-- then the command, e.g. -- some-cli acp")
    a = ap.parse_args(argv)
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        ap.error("give the command that speaks ACP: python -m ateam.acp_check -- some-cli acp")
    if any("=" not in e for e in a.env):
        ap.error("--env takes NAME=VALUE")
    with contextlib.redirect_stdout(sys.stderr):
        rep = check(command, a.model, a.second_model, a.timeout, dict(e.split("=", 1) for e in a.env),
                    say=lambda s: print(s, flush=True), base=a.dir)
    print(json.dumps(rep, indent=2) if a.json else "\n".join(lines(rep)))
    if rep.get("error"):
        return 2
    return 0 if all(f["result"] == OK for f in rep["findings"]) else 1


if __name__ == "__main__":
    sys.exit(main())
