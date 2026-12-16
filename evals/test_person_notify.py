"""A person's mail, for someone not watching the app (downstream ask #34).

Nothing wakes a person on the roster's `people`, and a remote member had no
way to hear that mail had landed or to pull it but reading the bus. Now a
person may name a `notify` command, run by the supervisor (debounced) when
mail lands for them, and GET /api/mail gives someone on a link of their own
what reached them, with ids to keep their own cursor.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))
sys.path.insert(0, str(ROOT / "evals" / "chat"))

from ateam import actions, channels, mcp_bus  # noqa: E402
from ateam.chat import people  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["manager", "coder"]


def roster(td, sink, debounce=60):
    (td / "roster.json").write_text(json.dumps({
        "people": [{"name": "Claude", "notify": {
            "command": [sys.executable, "-c",
                        f"import sys; open({str(sink)!r}, 'a').write(sys.stdin.read() + '\\n')"],
            "debounce_s": debounce}}],
        "agents": [{"name": a, "role": a} for a in AGENTS]}))


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "teams" / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    sink = tmp_path / "notified.jsonl"
    roster(td, sink)
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    monkeypatch.setenv("ATEAM_PEOPLE", str(tmp_path / "config" / "people.json"))
    channels.create(td, "platform", AGENTS)
    return td, sink


def notified(sink, n, wait=10.0):
    end = time.time() + wait
    while time.time() < end:
        rows = [json.loads(l) for l in sink.read_text().splitlines()] if sink.exists() else []
        if len(rows) >= n:
            return rows
        time.sleep(0.05)
    return [json.loads(l) for l in sink.read_text().splitlines()] if sink.exists() else []


def test_mail_for_a_person_runs_their_command_debounced(team):
    td, sink = team
    actions.dm(td, "coder", "old news", author="Claude")
    mcp_bus._send(FileTransport("manager"), {"to": "Claude", "content": "before the supervisor"})
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        t0 = time.time()
        sup._notify_people(now=t0)
        assert notified(sink, 1, wait=0.5) == [], "what came before is not announced"
        dm = mcp_bus._send(FileTransport("manager"), {"to": "Claude", "content": "Batch 1 is up."})
        assert "nothing wakes them" in dm
        sup._notify_people(now=t0 + 1)
        (first,) = notified(sink, 1)
        assert (first["person"], first["trigger"], first["count"]) == ("claude", "dm", 1)
        channels.post(FileTransport("coder"), td, "platform", "@Claude the fix is in")
        channels.post(FileTransport("coder"), td, "platform", "@Claude and the docs")
        sup._notify_people(now=t0 + 2)
        assert len(notified(sink, 2, wait=0.5)) == 1, "debounced"
        sup._notify_people(now=t0 + 62)
        second = notified(sink, 2)[1]
        assert (second["trigger"], second["count"], second["since"]) == ("mention", 2, first["msg_id"])
        sup._notify_people(now=t0 + 200)
        assert len(notified(sink, 3, wait=0.5)) == 2, "nothing new, nothing run"
    finally:
        sup.close()


def test_a_command_an_agent_writes_into_the_roster_is_not_run(team):
    td, sink = team
    (td / "roster.json").write_text(json.dumps({
        "people": ["Claude"], "agents": [{"name": a, "role": a} for a in AGENTS]}))
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        roster(td, sink, debounce=0)                    # behind the supervisor's back
        sup._notify_people()
        mcp_bus._send(FileTransport("manager"), {"to": "Claude", "content": "hi"})
        sup._notify_people()
        assert notified(sink, 1, wait=0.5) == []
    finally:
        sup.close()


def test_a_person_pulls_their_own_mail_with_a_cursor(team):
    from test_app_api import call, serve, App
    import threading
    td, _ = team
    app = App(td.parent.parent, [], "matt")
    httpd = serve(app, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    try:
        claude, stranger = people.add("Claude"), people.add("alice")
        mcp_bus._send(FileTransport("manager"), {"to": "Claude", "content": "one"})
        mcp_bus._send(FileTransport("manager"), {"to": "user", "content": "for Matt"})
        mcp_bus._send(FileTransport("coder"), {"to": "Claude", "content": "two"})
        status, got = call(port, "GET", "/api/mail?team=demo&limit=1", token=claude)
        assert status == 200 and got["who"] == "claude" and got["more"] is True
        assert [m["content"] for m in got["messages"]] == ["one"]
        got = call(port, "GET", f"/api/mail?team=demo&since={got['cursor']}", token=claude)[1]
        assert [m["content"] for m in got["messages"]] == ["two"] and got["messages"][0]["id"]
        again = call(port, "GET", f"/api/mail?team=demo&since={got['cursor']}", token=claude)[1]
        assert again["messages"] == [] and again["cursor"] == got["cursor"]
        status, err = call(port, "GET", "/api/mail?team=demo", token=stranger)
        assert status == 400 and "not on demo's roster" in err["error"]
        mine = call(port, "GET", "/api/mail?team=demo", token=app.token)[1]
        assert mine["who"] == "user" and "for Matt" in [m["content"] for m in mine["messages"]]
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
