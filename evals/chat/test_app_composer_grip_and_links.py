"""Two more from the same person:

8. "The drag to resize is in the lower right corner of the entry box, which
   only allows a little motion before hitting the bottom of the screen. It
   should be on the upper right and drag the top upward."
9. "Highlight a word, hit ctrl-k to bring up a name/link popup instead of
   always typing the []() md."

Checked live in the app as well: dragging the top edge up 150px took the box
from 58px to 212px and the messages above gave way; Ctrl+K on "runbook" with
https://example.com/run (book) wrote [runbook](https://example.com/run%20%28book%29).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "ateam/chat/static"


def test_the_message_box_grows_from_its_top_edge():
    html = (STATIC / "index.html").read_text()
    form = html[html.index('<form id="composer"'):]
    assert form.index('data-split="composer"') < form.index('<textarea id="input"')
    css = (STATIC / "app.css").read_text()
    assert ".composer textarea { width: 100%; resize: none;" in css     # no corner handle
    assert ".splitter.composer-grip { position: absolute; top: -4px;" in css
    app = (STATIC / "app.js").read_text()
    assert 'if (which === "composer") LAYOUT.composer = clamp(startH + startY - ev.clientY' in app
    assert '$("#input").style.height = LAYOUT.composer ? LAYOUT.composer + "px" : "";' in app


def test_the_thread_reply_box_grows_from_its_top_edge_too():
    """Reported after 4.23.0: the main box had moved its handle to the top,
    the reply box in the thread pane still had the browser's corner."""
    app = (STATIC / "app.js").read_text()
    form = app[app.index('<form class="thread-compose"'):][:600]
    assert form.index('data-split="thread"') < form.index("<textarea")
    css = (STATIC / "app.css").read_text()
    assert ".thread-compose textarea { width: 100%; resize: none;" in css
    assert ".thread-compose { position: sticky; bottom: 0;" in css   # at the foot of the pane
    assert "#drawer-thread:not(.hidden) { display: flex;" in css
    move = app[app.index('if (which === "thread") {'):][:500]
    assert "LAYOUT.thread = clamp(startH + startY - ev.clientY" in move
    assert '$("#drawer-thread").scrollTop += ta.offsetHeight - before;' in move
    assert 'ta.style.height = LAYOUT.thread ? LAYOUT.thread + "px" : "";' in app   # kept across threads


def test_the_reply_box_has_the_message_boxs_kind_attach_and_emoji():
    """ "The one in pane 3 doesn't have a way to attach, classify, or add
    emoji, the way the pane 2 box does." A reply went out as work, always."""
    app = (STATIC / "app.js").read_text()
    form = app[app.index('<form class="thread-compose"'):][:1200]
    assert '<select class="kind" title="Kind">${$("#kind").innerHTML}</select>' in form   # the same kinds
    assert "data-attach" in form and "data-emoji" in form
    assert 'const kind = thread ? "work"' not in app
    assert 'send(text, JSON.parse(form.dataset.where), form.dataset.thread, kind.value)' in app
    # one picker and one file input, aimed at the box whose button was pressed
    assert 'const btn = e.target.closest("#emoji, [data-emoji]");' in app
    assert 'S.emojiTa = btn.closest("form").querySelector("textarea");' in app
    assert 'S.attachTa = btn.closest("form").querySelector("textarea");' in app
    assert "uploadFiles([...e.target.files], ta)" in app
    # and the picker is moved out before a reply box it sits in is replaced
    draw = app[app.index("async function drawThread(id)"):][:1500]
    assert 'if (!kept && emo.closest("#drawer"))' in draw


def test_ctrl_k_on_a_selection_makes_a_link_and_otherwise_searches():
    app = (STATIC / "app.js").read_text()
    key = app[app.index("// Ctrl/⌘K searches"):app.index("function linkModal(ta)")]
    assert 'e.target.closest?.("#input, .thread-compose textarea, .edit-box textarea")' in key
    assert "if (ta && ta.selectionStart !== ta.selectionEnd) return linkModal(ta);" in key
    assert '$("#search").focus();' in key
    link = app[app.index("function linkModal(ta)"):][:2000]
    assert "const md = `[${text}](${url})`;" in link
    # what would end the markdown early is escaped or dropped
    assert '({ "(": "%28", ")": "%29" }[c] || "%20")' in link
    assert '.replace(/[[\\]\\n]/g, "")' in link
    assert 'ta.dispatchEvent(new Event("input", { bubbles: true }));' in link
