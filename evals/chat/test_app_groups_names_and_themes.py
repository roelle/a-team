"""Asked for by someone "using the crap out of" the chat page:

1. "Group and fold groups of channels. I'm accumulating a lot."
2. "Autocomplete (tab) channel names in references."
3. "Set color scheme."
4. "Alias for me: I look like my ldap now and I'd like to just have my name show."
5. "When I'm in a thread viewing an artifact and a new post comes into the
   thread, a-chat pulls me out of the artifact back into the thread."
7. "Besides just quiet posts, be able to only show posts in threads that
   mention me."
"""
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from ateam import actions, channels
from ateam.chat.server import App, serve

from test_app_api import call

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "ateam/chat/static"


@pytest.fixture
def server(tmp_path, monkeypatch):
    root = tmp_path / "teams"
    td = root / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [
        {"name": "coder", "role": "implements"}, {"name": "qa", "role": "reviews"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_BUS_TRANSPORT", raising=False)
    app = App(root, [], "roellem")
    httpd = serve(app, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    channels.create(td, "billing", ["coder", "qa"])
    channels.create(td, "release", ["qa"])
    yield app, httpd.server_address[1], td
    httpd.shutdown()


def post(app, port, path, body):
    return call(port, "POST", path, {"team": "demo", **body}, token=app.token)


def state(app, port):
    return call(port, "GET", "/api/state?team=demo", token=app.token)[1]


# --- 1. channel groups -------------------------------------------------------------

def test_a_channel_is_filed_under_a_group_and_taken_out_again(server):
    app, port, td = server
    code, r = post(app, port, "/api/channel", {"action": "group", "name": "billing", "group": "  Money   stuff "})
    assert code == 200 and r["group"] == "Money stuff"
    assert state(app, port)["channels"]["billing"]["group"] == "Money stuff"
    assert "group" not in state(app, port)["channels"]["release"]
    post(app, port, "/api/channel", {"action": "group", "name": "billing", "group": ""})
    assert "group" not in state(app, port)["channels"]["billing"]


def test_a_group_name_is_short_and_the_channel_must_exist(server):
    app, port, td = server
    code, r = post(app, port, "/api/channel", {"action": "group", "name": "billing", "group": "x" * 41})
    assert code == 400 and "40" in r["error"]
    code, r = post(app, port, "/api/channel", {"action": "group", "name": "nope", "group": "a"})
    assert code == 400 and "no channel" in r["error"]


def test_a_group_survives_other_channel_edits(server):
    app, port, td = server
    channels.set_group(td, "billing", "Money")
    channels.set_topic(td, "billing", "invoices")
    channels.set_members(td, "billing", remove=["qa"])
    assert channels.load(td)["billing"]["group"] == "Money"


def test_the_sidebar_folds_groups_and_keeps_the_open_channel_showing():
    app = (STATIC / "app.js").read_text()
    body = app[app.index("function channelsHTML(open)"):app.index("function toggleGroup(g)")]
    assert 'load("agychat.folded", {})' in body
    assert "rows.filter(([n]) => !fold || here(n))" in body      # a folded group still shows where you are
    assert "fold && keys.some(isUnread)" in body                 # and says when something in it is unread
    assert 'const gh = e.target.closest(".group-head[data-group]");' in app
    assert "groupMenu(gh.dataset.group" in app and "Rename group…" in app


# --- 2. #channel completion ----------------------------------------------------------

def test_typing_a_hash_offers_channels_and_tab_takes_one():
    app = (STATIC / "app.js").read_text()
    suggest = app[app.index("function mentionSuggest()"):app.index("function channelPick(name)")]
    assert "before.match(/(?:^|[\\s(])#([a-z0-9][a-z0-9_-]*)$/i)" in suggest
    assert 'data-chan="${esc(n)}"' in suggest and "!c.deleted" in suggest
    key = app[app.index("function mentionKey(e)"):]
    assert "if (it.dataset.chan) return channelPick(it.dataset.chan);" in key


# --- 3. colors ------------------------------------------------------------------------

def run_common(stored, script):
    if not shutil.which("node"):
        pytest.skip("needs node")
    prog = f"""
const vm = require("vm"), fs = require("fs");
const store = {{ "agychat.prefs": {json.dumps(json.dumps(stored))} }};
const root = {{ dataset: {{}} }};
const ctx = {{ localStorage: {{ getItem: (k) => store[k] ?? null, setItem: (k, v) => {{ store[k] = v; }} }},
              document: {{ addEventListener() {{}}, documentElement: root }}, Intl, console }};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / "common.js"))}, "utf8") + "\\n;globalThis.__out = (" + {json.dumps(script)} + ");", ctx);
process.stdout.write(JSON.stringify({{ out: ctx.__out, theme: root.dataset.theme ?? null }}));
"""
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_chosen_theme_is_set_on_the_page_and_none_follows_the_system():
    assert run_common({"theme": "dark"}, "1")["theme"] == "dark"
    assert run_common({"theme": "light"}, "1")["theme"] == "light"
    assert run_common({}, "1")["theme"] is None
    assert run_common({"theme": "purple"}, "1")["theme"] is None
    got = run_common({"theme": "dark"}, '(Prefs.theme = "", applyTheme(), 1)')
    assert got["theme"] is None


def test_the_stylesheet_has_both_themes_whatever_the_system_says():
    css = (STATIC / "app.css").read_text()
    assert ':root:not([data-theme="light"])' in css     # system dark, unless light was picked
    assert ':root[data-theme="dark"] {' in css           # dark, whatever the system


# --- 4. your name ------------------------------------------------------------------

def test_your_name_and_handles_go_on_the_roster(server):
    app, port, td = server
    code, op = post(app, port, "/api/operator", {"name": "Matt", "handles": ["@roellem", " mr "]})
    assert code == 200 and op["name"] == "Matt"
    assert op["handles"] == ["roellem", "mr", "Matt"]
    st = state(app, port)
    assert st["operator"]["name"] == "Matt" and st["operator_author"] == "roellem"
    assert "matt" in st["my_handles"] and "mr" in st["my_handles"]
    _, adm = call(port, "GET", "/api/admin?team=demo", token=app.token)
    assert adm["operator"]["name"] == "Matt" and adm["operator_author"] == "roellem"
    # the agents stay as they were
    assert [a["name"] for a in json.loads((td / "roster.json").read_text())["agents"]] == ["coder", "qa"]


def test_a_name_with_a_space_is_shown_but_is_not_a_handle(server):
    app, port, td = server
    _, op = post(app, port, "/api/operator", {"name": "Matt Roelle", "handles": []})
    assert op["name"] == "Matt Roelle" and op["handles"] == []


def test_a_handle_an_agent_already_has_is_refused_and_nothing_is_written(server):
    app, port, td = server
    before = (td / "roster.json").read_text()
    code, r = post(app, port, "/api/operator", {"name": "Matt", "handles": ["coder"]})
    assert code == 400 and "coder" in r["error"]
    assert (td / "roster.json").read_text() == before


def test_clearing_your_name_takes_the_operator_off_the_roster(server):
    app, port, td = server
    actions.set_operator(td, "Matt", ["roellem"])
    actions.set_operator(td, "", [])
    assert "operator" not in json.loads((td / "roster.json").read_text())


def test_what_you_posted_under_your_login_shows_your_name():
    app = (STATIC / "app.js").read_text()
    assert "return op && (!m.author || byOperator(m.author)) ? op" in app
    by = app[app.index("function byOperator(author)"):][:400]
    assert "S.state?.operator_author" in by and "op.handles" in by
    assert "posting as ${S.state.member ? S.state.author : nameOf(\"user\")}" in app


# --- 5. a reply does not take the panel away from an artifact ----------------------------

def test_a_reply_redraws_the_thread_only_when_it_is_in_front():
    app = (STATIC / "app.js").read_text()
    redraw = app[app.index("function redrawThread(id)"):][:300]
    assert "if (threadShown()) return openThread(id)" in redraw
    assert "S.threadStale = id;" in redraw and 'classList.add("has-new")' in redraw
    # every redraw that is not someone opening a thread goes through it
    assert "if (S.thread && (item.thread === S.thread || item.id === S.thread)) redrawThread(S.thread);" in app
    assert "openThread(S.thread);" not in app.replace("S.threadStale = null; openThread(S.thread)", "")
    drawer = app[app.index("function openDrawer(tab)"):app.index("function redrawThread(id)")]
    assert "if (S.threadStale && S.threadStale === S.thread)" in drawer


# --- 7. only what mentions you ---------------------------------------------------------

def test_only_me_keeps_the_posts_whose_thread_mentions_you():
    app = (STATIC / "app.js").read_text()
    mine = app[app.index("function threadsForMe()"):app.index("function renderMessages()")]
    assert "if (forMe(m)) { out.add(m.id); if (m.thread) out.add(m.thread); }" in mine
    render = app[app.index("function renderMessages()"):][:2000]
    assert "if (onlyMe && !onlyMe.has(m.id)) continue;" in render
    assert 'data-show-all="1"' in render
    assert '<input id="only-me" type="checkbox"> only @me' in (STATIC / "index.html").read_text()



def test_only_me_reaches_into_the_thread_too():
    """Asked for after 4.22.0: "inside the thread I had thought the messages
    that weren't @me would be suppressed there too." The thread keeps the
    post it answers and your own replies, so what mentions you reads as a
    conversation; Show all there is for that thread only."""
    app = (STATIC / "app.js").read_text()
    draw = app[app.index("async function drawThread(id)"):][:5000]
    assert 'const onlyMe = $("#only-me").checked && S.threadAll !== id;' in draw
    assert 'messages.filter((m) => m.id === id || m.from === "user" || forMe(m))' in draw
    assert 'data-thread-all="1"' in draw
    assert 'if (S.thread !== id && S.threadAll !== id) S.threadAll = null;' in draw
    assert 'if (e.target.closest("[data-thread-all]")) { S.threadAll = S.thread; return openThread(S.thread).catch(() => {}); }' in app
    toggle = app[app.index('$("#only-me").onchange'):][:300]
    assert "openThread(S.thread)" in toggle      # the open thread follows the toggle
    show = app[app.index("  if (m.thread) {"):][:200]
    assert "S.threadAll = m.thread" in show      # going to a reply that is hidden shows it


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
