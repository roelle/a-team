"""Links to messages that agents can write. Downstream #36: the page opens
#msg=<id> links, but an agent cannot write one, because the renderer took
only a full same-origin URL and an agent does not know the address the page
is served at. Now [label](#msg=<id>) and a bare msg:<id> are links too, and
search finds a message by its id. The page's own renderer is run under node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ateam.record import Record

ROOT = Path(__file__).resolve().parents[2]
COMMON = ROOT / "ateam/chat/static/common.js"
ID = "0123456789ab"

# What app.js gives the renderer, at http://h:1/?team=demo: a link into the
# app is named "a message" until hydrateLinks looks the message up.
CTX = """
const ORIGIN = "http://h:1";
Object.assign(RenderCtx, {
  appHref: (r) => /^(#|\\/?\\?|\\/#)/.test(r)
    ? new URL(r.startsWith("#") ? `/?team=demo${r}` : r, ORIGIN).href : null,
  msgURL: (id) => `${ORIGIN}/?team=demo#msg=${encodeURIComponent(id)}`,
  appLink: (u) => { const x = new URL(u); return x.origin === ORIGIN && x.hash.includes("msg=")
    ? { label: "↪ a message", title: u } : null; },
});
"""


def render(text: str) -> str:
    prog = f"""
const vm = require("vm"), fs = require("fs");
const ctx = {{ localStorage: {{ getItem: () => null, setItem() {{}} }},
              document: {{ addEventListener() {{}} }}, Intl, console, URL, URLSearchParams }};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(COMMON))}, "utf8") + {json.dumps(CTX)}
  + "\\n;globalThis.__out = markdownHTML(" + {json.dumps(json.dumps(text))} + ", RenderCtx);", ctx);
process.stdout.write(ctx.__out);
"""
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout


needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


@needs_node
def test_a_relative_link_to_a_message_opens_it_here():
    for link in (f"#msg={ID}", f"/?team=demo#msg={ID}", f"?team=demo#channel=ops&msg={ID}"):
        html = render(f"see [the plan]({link})")
        assert 'class="app-link"' in html and ">the plan</a>" in html, link
        assert f'href="http://h:1/?team=demo#' in html and f"msg={ID}" in html, link
        assert "pill-file" not in html, link


@needs_node
def test_a_bare_message_id_is_a_link_to_it():
    html = render(f"as in msg:{ID}, settled")
    assert html.count('class="app-link"') == 1
    assert f'href="http://h:1/?team=demo#msg={ID}"' in html and "↪ a message" in html


@needs_node
def test_only_a_whole_id_outside_code_is_a_link():
    for text in (f"`msg:{ID}`", f"msg:{ID}cd", f"msg:{ID[:8]}", f"/tmp/msg:{ID}", f"xmsg:{ID}"):
        assert 'class="app-link"' not in render(text), text


def test_the_page_gives_the_renderer_both():
    app = (ROOT / "ateam/chat/static/app.js").read_text()
    assert "appHref: (r) =>" in app and "msgURL: (id) => appURL(" in app


def test_search_finds_a_message_by_its_id_first(tmp_path):
    td = tmp_path / "team"
    td.mkdir()
    rows = [{"id": ID, "ts": "2026-12-21 10:00:00", "from": "coder", "to": "qa",
             "content": "the plan is ready"},
            {"id": "ffffffffffff", "ts": "2026-12-21 10:01:00", "from": "qa", "to": "coder",
             "content": f"about {ID[:6]}: nothing"}]
    (td / "bus.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    rec = Record(td)
    for q in (ID, f"msg:{ID}", ID.upper()):
        hits = rec.search(q)
        assert hits and hits[0]["item"]["id"] == ID, q
    assert rec.search("plan is ready")[0]["item"]["id"] == ID
