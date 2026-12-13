"""The same downstream team's memory and review requests (priority 2).

8. Pinned memories. The recall judge is told to choose none unless one
   clearly applies; in one agent's hour of writing documents it showed
   nothing on 5 of 6 wakes, with both of its memories on how to
   communicate in the pool every time. A pinned memory skips the judge:
   it is shown, short, on every wake. At most five.
9. Principles. A rule of conduct applies to messages that share no words
   with it, and a judge tuned against decoys turned it away. Principles
   are judged on their own prompt and count, every one a candidate.
10. Findings as data. 63% of 177 findings over two weeks saved no lesson;
    findings were one string with a hand-written "F<n> [R1|comms|BLK]"
    format nothing checked. Now a list, answerable, and counted by author
    and axis.
11. Reference material out of memory. 2,420 saves; recipes and tables
    crowded out principles. distill_memory moves one to a shared note and
    leaves a pointer; the memory review names the candidates.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import actions, mcp_bus, mcp_memory, memory_log, memory_meta, recall  # noqa: E402
from ateam.record import Record  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402
from fixture_runner import ScriptedRunner  # noqa: E402

AGENTS = ["manager", "coder", "qa"]
TALK = ("When you answer the operator, answer in the thread they wrote in, "
        "lead with the decision, and say what you need from them.")


@pytest.fixture
def team(tmp_path, monkeypatch):
    td = tmp_path / "teams" / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({"agents": [{"name": a} for a in AGENTS]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("ATEAM_DURABLE_DIR", str(td.parent))
    monkeypatch.setenv("ATEAM_SHARED_DIR", str(tmp_path / "shared"))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    for var in ("ATEAM_WORKSPACE", "ATEAM_MEMORY_STORE", "ATEAM_MEMORY_CONFIG", "ATEAM_OBSERVER"):
        monkeypatch.delenv(var, raising=False)
    return td


def tools(team, agent="coder"):
    return mcp_memory.handlers(memory_log.open_store(team, agent), team)


def save(team, name, body="x", agent="coder", **extra):
    return tools(team, agent)["save_memory"]({"name": name, "description": name,
                                              "content": body, **extra})


# --- 8. pinned ------------------------------------------------------------------------------

def test_a_pinned_memory_is_on_every_wake_short_and_out_of_recall(team):
    out = save(team, "talk-to-operator", TALK + " " + "More detail. " * 60, pinned=True)
    assert "[pinned: shown, short, on every wake]" in out
    assert "[talk-to-operator] [pinned]" in tools(team)["memory_index"]({})
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        notes = sup._wake_notes("coder", [])         # no words in common with anything
    finally:
        sup.close()
    assert "[Pinned: what you keep in front of you on every wake]" in notes
    assert "lead with the decision" in notes and "read_memory('talk-to-operator')" in notes
    assert len(notes) < 600
    assert "talk-to-operator" not in {m["id"] for m in recall.AgentRecall(team, "coder").memories()}


def test_at_most_five_are_pinned_and_unpinning_takes_one_off(team):
    for i in range(5):
        save(team, f"p{i}", pinned=True)
    out = save(team, "p5", pinned=True)
    assert out.startswith("[error: you have 5 pinned memories")
    assert save(team, "p0", "x", pinned=False).startswith("[memory 'p0' updated]")
    assert "[pinned" in save(team, "p5", pinned=True)
    save(team, "p1", "rewritten without saying")            # left out: stays pinned
    assert memory_meta.pinned(memory_log.open_store(team, "coder").read("p1"))


def test_the_operator_pins_from_the_app_and_saving_keeps_triggers(team):
    save(team, "kubectl", "use --context staging", triggers="Bash(kubectl *)")
    actions.save_memory(team, "coder", "kubectl", "use --context staging, always",
                        "kubectl", pinned=True, kind="principle")
    mem = next(m for m in Record(team).memories("coder") if m["name"] == "kubectl")
    assert mem["pinned"] and mem["kind"] == "principle" and mem["triggers"] == ["Bash(kubectl *)"]
    assert mem["body"] == "use --context staging, always"


# --- 9. principles ---------------------------------------------------------------------------------

class Judge:
    """Picks every principle it is shown; for details, the one sharing a word."""
    available = True

    def __init__(self):
        self.prompts = []

    def embed(self, texts, task):
        raise RuntimeError("no embeddings")

    def ask(self, prompt):
        self.prompts.append(prompt)
        ids = [b.split('">', 1)[0] for b in prompt.split('<memory id="')[1:]]
        if prompt.startswith(recall.PRINCIPLE_PROMPT[:60]) or "principles it holds" in prompt:
            return {"apply": ids}
        msg = set(recall.terms(prompt.split("<message>")[1].split("</message>")[0]))
        hit = [i for i, b in zip(ids, prompt.split('<memory id="')[1:])
               if msg & set(recall.terms(b.split('">', 1)[1]))]
        return {"apply": hit[:1]}


def test_principles_are_judged_apart_and_reach_a_message_with_no_words_in_common(team):
    save(team, "thread-replies", TALK, kind="principle")
    save(team, "evidence-first", "Show the evidence before the conclusion.", kind="principle")
    save(team, "say-no", "Decline work outside your role; name who owns it.", kind="principle")
    save(team, "invoice-dedupe", "Dedupe invoices on their number before summing.")
    judge = Judge()
    ar = recall.AgentRecall(team, "coder", backend=judge)
    res = ar.recall("invoices summed twice, totals look high")
    assert [m["id"] for m in res["picked"]][-1] == "invoice-dedupe"
    assert len(res["principles"]) == 2                     # max_principles
    principle_prompts = [p for p in judge.prompts if "principles it holds" in p]
    detail_prompts = [p for p in judge.prompts if "lessons it saved" in p]
    assert len(principle_prompts) == 1 and all(
        n in principle_prompts[0] for n in ("thread-replies", "evidence-first", "say-no"))
    assert "thread-replies" not in detail_prompts[0]


def test_a_stronger_judge_can_be_named_for_principles(team, monkeypatch):
    save(team, "thread-replies", TALK, kind="principle")
    strong = Judge()
    seen = []
    monkeypatch.setattr(recall, "backend_for",
                        lambda cfg: seen.append(cfg["judge"]) or strong)
    ar = recall.AgentRecall(team, "coder", cfg={**recall.DEFAULTS, "principle_judge": "big-model"},
                            backend=Judge())
    res = ar.recall("anything at all")
    assert seen == ["big-model"] and res["principles"] == ["thread-replies"]
    assert any("principles it holds" in p for p in strong.prompts)


# --- 10. findings ---------------------------------------------------------------------------------

@pytest.fixture
def report(team, tmp_path):
    doc = tmp_path / "report.md"
    doc.write_text("# Q3 audit\n\nRevenue fell 4% because three invoices were double-counted.\n")
    load_transport("coder").send("manager", "report is at " + str(doc))    # coder worked
    return doc


def review(doc, verdict="changes_requested", **extra):
    args = {"what": "Q3 audit report", "author": "coder", "verdict": verdict,
            "deliverable": str(doc), "task_id": "t1",
            "criteria": [{"requirement": "give a dollar figure", "met": False,
                          "why": "only a percentage"}]}
    args.update(extra)
    return mcp_bus._record_review(FileTransport("qa"), args)


def test_findings_are_a_list_the_author_answers_and_the_team_counts(team, report):
    out = review(report, finding_list=[
        {"text": "No dollar figure", "axis": "correctness", "severity": "high"},
        {"text": "Buried the conclusion", "axis": "comms"}])
    assert out.startswith("[review recorded:")
    row = json.loads((team / "reviews.jsonl").read_text().splitlines()[-1])
    assert [(f["id"], f["round"], f["axis"]) for f in row["finding_list"]] == [
        ("F1", 1, "correctness"), ("F2", 1, "comms")]
    assert "F1 [correctness] No dollar figure" in row["findings"]          # text kept for old readers
    coder, qa = FileTransport("coder"), FileTransport("qa")
    assert "the author answers it" in mcp_bus._answer_finding(
        qa, {"task_id": "t1", "finding_id": "F1", "why": "x"})
    assert "has a finding 'F9'" in mcp_bus._answer_finding(
        coder, {"task_id": "t1", "finding_id": "F9", "why": "x"})
    assert mcp_bus._answer_finding(coder, {"task_id": "t1", "finding_id": "F1",
                                           "why": "I summarized from the chart",
                                           "change": "added the figure"}).startswith("[answered F1")
    listed = mcp_bus._list_reviews(qa, "t1")
    assert "F1 [round 1, correctness, high] No dollar figure" in listed
    assert "answered by coder: I summarized from the chart -- changed: added the figure" in listed
    week = Record(team).review_defects()
    assert week["findings"] == 2 and week["answered"] == 1
    assert {(r["author"], r["axis"], r["answered"]) for r in week["rows"]} == {
        ("coder", "correctness", 1), ("coder", "comms", 0)}


def test_a_second_review_is_round_two_and_a_string_still_works(team, report):
    review(report, finding_list=[{"text": "No dollar figure"}])
    review(report, finding_list=[{"text": "Figure is wrong"}])
    rows = [json.loads(l) for l in (team / "reviews.jsonl").read_text().splitlines()]
    assert rows[-1]["finding_list"][0]["round"] == 2
    assert review(report, findings="just text").startswith("[review recorded:")
    assert Record(team).review_defects()["untagged"] == 1
    assert "no text" in review(report, finding_list=[{"axis": "comms"}])


# --- 11. reference material ----------------------------------------------------------------------

RECIPE = "| step | command |\n|---|---|\n" + "\n".join(f"| {i} | make stage{i} |" for i in range(12))


def test_a_recipe_moves_to_a_shared_note_and_leaves_a_pointer(team, tmp_path):
    save(team, "build-recipe", RECIPE, triggers="Bash(make *)")
    out = tools(team)["distill_memory"]({"name": "build-recipe", "note_path": "wiki/recipes.md"})
    note = tmp_path / "shared" / "wiki" / "recipes.md"
    assert out.startswith("[moved 'build-recipe' to") and "make stage11" in note.read_text()
    left = memory_log.open_store(team, "coder").read("build-recipe")
    assert str(note) in left and "make stage11" not in left
    assert "Bash(make *)" in left                                   # still comes up before make
    assert any(a["name"] == "build-recipe" for a in Record(team).memory_archive("coder"))
    save(team, "deploy-recipe", RECIPE)
    tools(team)["distill_memory"]({"name": "deploy-recipe", "note_path": str(note)})
    assert note.read_text().count("## ") == 2                       # added to the note


def test_a_note_in_the_team_directory_is_refused(team):
    save(team, "build-recipe", RECIPE)
    out = tools(team)["distill_memory"]({"name": "build-recipe",
                                         "note_path": str(team / "notes.md")})
    assert "team directory" in out
    assert "make stage11" in memory_log.open_store(team, "coder").read("build-recipe")


def test_the_memory_review_names_what_reads_like_reference(team, monkeypatch):
    save(team, "build-recipe", RECIPE)
    save(team, "short-lesson", "Run the real binary, not the mock.")
    monkeypatch.setenv("ATEAM_AGENT", "coder")
    sup = Supervisor(AGENTS, ScriptedRunner({}), quiet=True)
    try:
        prompt = sup._memory_review_prompt("coder")
    finally:
        sup.close()
    assert "distill_memory moves it there" in prompt
    assert "These read like it: build-recipe (a table)." in prompt and "short-lesson (" not in prompt


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
