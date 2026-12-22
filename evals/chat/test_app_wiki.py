"""The wiki shows one page at a time, and its pages link to each other.
Asked for: "the wiki doesn't really work like a wiki. It could use a sidebar
and use links a lot more - just show one thing at a time? [...] I can't and
never use it. Too clunky." The page's own script is run under node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ateam import actions, memory_log
from ateam.chat.teams import Team
from test_app_api import team  # noqa: F401  (a fixture)

STATIC = Path(__file__).resolve().parents[2] / "ateam/chat/static"
node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

NORMS = """# Norms

Be better tomorrow.

## How we ship
See `release-steps`. Never on a Friday.

```
## not a heading
```

## How we review
Run the proof.
"""


def memory(name, body="", **kw):
    return {"name": name, "description": "", "content": body, "body": body, "when": "2026-12-20 10:00:00",
            "why": "", "pinned": False, "kind": "detail", "triggers": [], "t": 1, "cut": False, **kw}


RAW = {"norms": NORMS, "tasks": {"task_abc12345": {"id": "task_abc12345", "title": "Fix the gate", "status": "done"}},
       "messages": {"0123456789ab": {"from": "qa", "ts": "2026-12-20 10:00:00", "t": 1, "text": "it <fails>"}},
       "memories": {
           "coder": [memory("release-steps", "Tag it. See proof-first and [[flaky]] and task_abc12345, 0123456789ab."),
                     memory("notes", "just notes"), memory("handover-2026-12-20-2345", "x")],
           "qa": [memory("proof-first", "Before release-steps. ref ffffffffffff no-such-page"),
                  memory("flaky", "flaky tests"), memory("release-steps", "qa's own")]}}


def run(script: str, raw=RAW, hash_=""):
    """Load the page's scripts against a document that does nothing, index
    `raw`, and print the JSON of `script`'s value."""
    prog = f"""
const vm = require("vm"), fs = require("fs");
const el = () => ({{ addEventListener() {{}}, classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }}, querySelector: () => null,
                    setAttribute() {{}}, options: [] }});
const ctx = {{ localStorage: {{ getItem: () => null, setItem() {{}} }}, location: {{ hash: {json.dumps(hash_)}, search: "", href: "" }},
              document: {{ addEventListener() {{}}, querySelector: el, documentElement: {{ dataset: {{}} }}, body: el() }},
              window: {{ addEventListener() {{}} }}, history: {{}}, fetch: () => new Promise(() => {{}}), URLSearchParams, Intl, console, setTimeout, clearTimeout }};
vm.createContext(ctx);
const src = ["common.js", "wiki.js"].map((f) => fs.readFileSync({json.dumps(str(STATIC))} + "/" + f, "utf8")).join("\\n;\\n");
vm.runInContext(src + "\\n;W.team = 'demo'; W.state = {{ agents: [{{ name: 'coder' }}, {{ name: 'qa', alias: 'Quinn' }}], channels: {{}} }}; index("
  + {json.dumps(json.dumps(raw))} + ");globalThis.__out = (" + {json.dumps(script)} + ");", ctx);
process.stdout.write(JSON.stringify(ctx.__out));
"""
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@node
def test_the_norms_are_pages_by_section_and_a_fence_is_not_a_heading():
    got = run("[W.sections.map((s) => [s.id, s.title]), W.intro]")
    assert got == [[["how-we-ship", "How we ship"], ["how-we-review", "How we review"]], "Be better tomorrow."]
    page = run("normsPage('how-we-ship')")
    assert "Never on a Friday" in page and "Run the proof" not in page
    assert '#norms=how-we-review' in page, "the next section is a link"


@node
def test_a_memory_named_in_another_is_a_link_and_shows_who_links_to_it():
    page = run("(W.from = 'coder', W.here = 'coder/release-steps', memoryPage(W.byKey.get('coder/release-steps')))")
    assert 'href="#page=qa/proof-first"' in page and 'href="#page=qa/flaky"' in page
    assert "Fix the gate" in page and "/board?team=demo#task=task_abc12345" in page
    assert 'href="/?team=demo#msg=0123456789ab"' in page and "it &lt;fails&gt;" in page
    # The norms name release-steps; qa's page means qa's own of that name.
    assert run("[W.byKey.get('coder/release-steps').norms.length, W.byKey.get('qa/release-steps').linked.size,"
               " W.byKey.get('coder/release-steps').linked.size]") == [1, 1, 0]


@node
def test_a_one_word_name_and_an_unknown_name_are_left_as_text():
    text = run("inlineHTML('some notes on a flaky test, no-such-page, ffffffffffff, a/release-steps/b')")
    assert "<a" not in text
    assert run("inlineHTML('`notes` and [[notes|these]]')").count('href="#page=coder/notes"') == 2


@node
def test_names_read_as_titles():
    assert run("['handover-2026-12-20-2345', 'proof_first', 'runs-2026-12-20'].map(titled)") == [
        "Handover 2026-12-20 23:45", "Proof first", "Runs 2026-12-20"]


@node
def test_a_search_takes_every_word_and_puts_titles_first():
    raw = {**RAW, "memories": {"coder": [memory("alpha", "about the gate and proof"), memory("gate-proof", "x"), memory("other", "gate")]}}
    page = run("findPage('gate proof')", raw)
    assert "2 pages" in page and page.index("#page=coder/gate-proof") < page.index("#page=coder/alpha")
    assert "<img" not in run("findPage('<img src=x>')")


@node
def test_a_memory_too_long_to_show_whole_cannot_be_edited_here():
    """Saving what the page has would have cut the rest off."""
    raw = {**RAW, "memories": {"coder": [memory("long-one", "x", cut=True), memory("short-one", "x")]}}
    assert "data-edit" not in run("memoryPage(W.byKey.get('coder/long-one'))", raw)
    assert "data-edit" in run("memoryPage(W.byKey.get('coder/short-one'))", raw)


def test_what_the_pages_name_comes_with_them(team):  # noqa: F811
    _, td, _ = team
    said = actions.post(td, "general", "the gate is stuck")["id"]
    other = actions.post(td, "general", "elsewhere")["id"]
    store = memory_log.open_store(td, "qa")
    store.save("gate", "when the gate sticks", f"see {said}, not ffffffffffff")
    store.save("long", "", "y" * 20_500)
    store.close()
    got = Team(td).wiki()
    assert got["messages"][said]["text"] == "the gate is stuck" and other not in got["messages"]
    assert set(got["messages"]) == {said}
    by_name = {m["name"]: m for m in got["memories"]["qa"]}
    assert by_name["gate"]["description"] == "when the gate sticks" and not by_name["gate"]["cut"]
    assert by_name["long"]["cut"] and len(by_name["long"]["body"]) <= 20_000
