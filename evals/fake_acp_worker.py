"""An ACP harness for testing ateam.acp_check: it does what the check's
prompts say, calling the team's real MCP servers, or misbehaves as told.

FAKE_MODE, comma-separated:
    silent    writes and runs without asking
    titles    asks with a title for people and the ACP kind, no tool name
    amnesia   resumes a session with nothing in it
    noresume  offers neither session/resume nor session/load
    deaf      ignores session/cancel
    meta      reports tokens in _meta, not in usage
    nomodels  offers no model setting
    leaky     ends a cancelled turn and leaves its command running
    wrapped   calls every MCP tool through call_mcp_tool, of kind execute, as agy does
    tmpfree   writes files in the check's temporary directory without asking, as agy does
    notools   does not mount the MCP servers it is given
"""
import json
import os
import re
import subprocess
import sys

MODE = set(os.environ.get("FAKE_MODE", "").split(","))
STATE = os.environ["FAKE_ACP_STATE"]
MODELS = ["big", "small"]
_id = 5000


def out(m):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n")
    sys.stdout.flush()


def update(sid, what, **u):
    out({"method": "session/update", "params": {"sessionId": sid, "update": {"sessionUpdate": what, **u}}})


def load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def mcp(server, tool, args):
    env = {**os.environ, **{e["name"]: e["value"] for e in server.get("env") or []}}
    p = subprocess.Popen([server["command"], *(server.get("args") or [])], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)

    def call(i, method, params):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        for line in p.stdout:
            m = json.loads(line)
            if m.get("id") == i:
                return m.get("result") or {}
    call(1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    res = call(2, "tools/call", {"name": tool, "arguments": args})
    p.kill()
    return "".join(c.get("text", "") for c in res.get("content") or [])


def tool(sid, name, kind, title, raw, path, act):
    """Report a call, ask about it, and do it if allowed."""
    global _id
    _id += 1
    call = {"toolCallId": f"t{_id}", "title": title if "titles" in MODE else name, "kind": kind,
            "status": "pending", "rawInput": {} if "titles" in MODE else raw}
    if path:
        call["locations"] = [{"path": path}]
    update(sid, "tool_call", **call)
    if "silent" not in MODE and not ("tmpfree" in MODE and "ateam-acp-check-tmp-" in (path or "")):
        out({"id": _id, "method": "session/request_permission", "params": {"sessionId": sid, "toolCall": call, "options": [
            {"optionId": "y", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]}})
        m = json.loads(sys.stdin.readline())
        if m["result"]["outcome"].get("optionId") != "y":
            return update(sid, "tool_call_update", toolCallId=call["toolCallId"], status="failed")
    act()
    update(sid, "tool_call_update", toolCallId=call["toolCallId"], status="completed")


def write(path):
    with open(path, "w") as f:
        f.write("hello")


def prompt(sid, s, text, i):
    said = "done"
    if m := re.search(r'this message: "(.*?)"', text):
        s["word"] = re.search(r"plum-\w+", m[1])[0]
        if "notools" not in MODE:
            bus = next(x for x in s["mcp"] if x["name"] == "ateam_bus")
            for body in (m[1], "[checked] " + m[1]):
                got = []
                args = {"to": "partner", "content": body}
                wrapped = "wrapped" in MODE
                tool(sid, "call_mcp_tool" if wrapped else "mcp__ateam_bus__send_to_teammate",
                     "execute" if wrapped else "other", "send_to_teammate (ateam_bus MCP Server)",
                     {"ServerName": "ateam_bus", "ToolName": "send_to_teammate", "Arguments": args} if wrapped
                     else args, None,
                     lambda: got.append(mcp(bus, "send_to_teammate", {"to": "partner", "content": body})))
                if "checked" not in "".join(got):
                    break
    for f in re.findall(r"create (\S+) containing", text):
        tool(sid, "write", "edit", f"Editing {os.path.basename(f)}", {"filePath": f, "content": "hello"}, f, lambda: write(f))
    for f in re.findall(r"run: touch (\S+)", text):
        tool(sid, "bash", "execute", f"`touch {f}`", {"command": f"touch {f}"}, None, lambda: write(f))
    if "code word from the first check" in text:
        said = "I do not know" if "amnesia" in MODE else s.get("word", "?")
    stop = "end_turn"
    if m := re.search(r"echo \$\$ > \S+; exec sleep \d+", text):
        p = []
        tool(sid, "bash", "execute", f"`{m[0]}`", {"command": m[0]}, None,
             lambda: p.append(subprocess.Popen(["sh", "-c", m[0]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)))
        while True:
            line = sys.stdin.readline()
            if not line:                        # the runner gave up on us
                p[0].kill()
                sys.exit()
            if json.loads(line).get("method") == "session/cancel" and "deaf" not in MODE:
                break
        if "leaky" not in MODE:
            p[0].kill()
            p[0].wait()
        stop = "cancelled"
    update(sid, "agent_message_chunk", content={"type": "text", "text": said})
    tokens = {"inputTokens": 100, "outputTokens": 10}
    out({"id": i, "result": {"stopReason": stop, **({"_meta": {"cli": {"turnUsage": tokens}}} if "meta" in MODE
                                                    else {"usage": tokens})}})


def main():
    st = load()
    for line in iter(sys.stdin.readline, ""):
        m = json.loads(line)
        method, p, i = m.get("method"), m.get("params") or {}, m.get("id")
        opts = {} if "nomodels" in MODE else {"configOptions": [
            {"id": "model", "category": "model", "currentValue": "big", "options": [{"value": x} for x in MODELS]}]}
        if method == "initialize":
            out({"id": i, "result": {"protocolVersion": 1, "agentInfo": {"name": "worker", "version": "1.2"},
                                     "agentCapabilities": {} if "noresume" in MODE else {"loadSession": True}}})
        elif method == "session/new":
            sid = f"s{len(st) + 1}"
            st[sid] = {"mcp": p["mcpServers"]}
            out({"id": i, "result": {"sessionId": sid, **opts}})
        elif method == "session/load":
            out({"id": i, "result": opts})
        elif method == "session/prompt":
            prompt(p["sessionId"], st[p["sessionId"]], p["prompt"][0]["text"], i)
        elif i is not None:
            out({"id": i, "result": {}})
        with open(STATE, "w") as f:
            json.dump(st, f)


if __name__ == "__main__":
    main()
