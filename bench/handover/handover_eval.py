"""How much of what an agent needed next does a handover carry?

An agent whose context passes a limit can be moved to a fresh conversation
with a handover note instead of re-reading everything on every step. This
measures handover notes offline, on real conversations, before any are used
on a team.

For each conversation (an OpenCode export, `opencode export <session>`) it
cuts where the context first reaches --cut tokens. What came after the cut
is what the agent went on to do; the facts it used there that it already
had before the cut -- files, branches, commits, task and message ids, test
names -- are what a handover had to carry. Each method writes a handover
from the part before the cut, and is scored on how many of those facts it
names (recall), how long it is, and what it cost. A judge model from another
vendor may also rate, 1-5, whether the agent could have carried on from it.

    python bench/handover/handover_eval.py run EXPORT.json [...] \\
        --methods none,tail,facts,self,flash --cut 100000 --out results.jsonl
    python bench/handover/handover_eval.py report results.jsonl

Models go through any OpenAI-compatible endpoint (--base-url, key in the
variable --key-env names; OpenRouter by default). "self" is the
conversation's own model writing its handover, as an agent would; "flash"
and "--summarizer" are a cheaper model writing it from the transcript, as
Amp's Handoff does; "tail" and "facts" use no model at all.

Recall is a proxy: a fact named is not a fact understood, and the next step
is not scored except by the judge. The online test -- tasks finished per
dollar with and without handovers -- is the one that decides.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

TOOL_OUT_CHARS = 1500
HANDOVER_PROMPT = """Your conversation has grown long, so you will continue this work in a fresh one. Everything above is about to be cleared. Write the handover your next self will start from: it will see only this note, the team's tools, and the same files.

Say, briefly and concretely:
- the goal you are working toward and who asked for it
- where things stand: what is done (with branch, commit, file paths), what is half done
- what you were about to do next, and the exact command or file
- facts you found that cost effort to learn: errors and their causes, test names, ids of tasks, messages and threads you must answer in
- anything you promised someone

No preamble, no advice for others. Plain text or short lists, as long as it needs to be and no longer."""

SUMMARIZER_PROMPT = """Below is the transcript of an AI agent's working conversation, which is being cut here because it grew too long. The agent will continue in a fresh conversation that starts only from the note you write.

{instructions}

<transcript>
{transcript}
</transcript>"""

JUDGE_PROMPT = """An AI agent's long working conversation was cut and replaced by a handover note. Below are the note and what the agent actually did next in the original conversation.

<handover>
{handover}
</handover>

<what_came_next>
{after}
</what_came_next>

Starting from only the note (plus the files and tools it had), could the agent have carried on the way it did? 5: everything it needed is there. 3: it would re-discover some things. 1: it would be lost. Return JSON {{"score": 1-5, "missing": "the most important thing the note lacked, or empty"}}."""

# prices per million tokens, for cost when the endpoint does not report it
PRICES = {}


# --- the conversation ----------------------------------------------------------------------

def load(path) -> dict:
    d = json.loads(Path(path).read_text())
    steps = []
    for m in d.get("messages", []):
        i = m.get("info") or {}
        t = i.get("tokens") or {}
        ctx = (t.get("input") or 0) + ((t.get("cache") or {}).get("read") or 0) \
            + ((t.get("cache") or {}).get("write") or 0)
        parts = []
        for p in m.get("parts", []):
            if p.get("type") == "text" and (p.get("text") or "").strip():
                parts.append({"kind": "text", "text": p["text"]})
            elif p.get("type") == "tool":
                st = p.get("state") or {}
                out = st.get("output")
                parts.append({"kind": "tool", "tool": p.get("tool"), "input": st.get("input") or {},
                              "output": out if isinstance(out, str) else json.dumps(out or "")})
        steps.append({"role": i.get("role"), "ctx": ctx, "parts": parts})
    model = (d.get("info") or {}).get("model") or {}
    return {"id": (d.get("info") or {}).get("id"), "steps": steps,
            "model": f"{model.get('providerID')}/{model.get('id')}" if model else None}


def render(steps, tool_chars=TOOL_OUT_CHARS) -> str:
    out = []
    for s in steps:
        for p in s["parts"]:
            if p["kind"] == "text":
                out.append(f"[{s['role']}] {p['text']}")
            else:
                args = json.dumps(p["input"])[:600]
                res = p["output"]
                if len(res) > tool_chars:
                    res = res[:tool_chars // 2] + f"\n...[{len(res) - tool_chars} chars]...\n" + res[-tool_chars // 2:]
                out.append(f"[tool {p['tool']}] {args}\n{res}")
    return "\n\n".join(out)


def cut_at(conv: dict, tokens: int, after: int):
    """(index of the first assistant step at or past `tokens`, end of the
    window after it), or None when the conversation never gets there or ends
    too soon after."""
    asst = [i for i, s in enumerate(conv["steps"]) if s["role"] == "assistant"]
    for n, i in enumerate(asst):
        if conv["steps"][i]["ctx"] >= tokens:
            if len(asst) - n - 1 < after // 3:
                return None
            end = asst[min(n + after, len(asst) - 1)] + 1
            return i + 1, end
    return None


# --- facts ---------------------------------------------------------------------------------

PATH = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.(?:py|md|js|json|jsonl|toml|txt|sh|yml|yaml))\b")
IDS = [re.compile(r"\btask_[0-9a-f]{8}\b"), re.compile(r"\bses_[0-9A-Za-z]{20,}\b"),
       re.compile(r"\bv\d+\.\d+\.\d+\b"), re.compile(r"\btest_[a-z0-9_]{12,}\b")]
BRANCH = re.compile(r"(?:checkout -b|switch -c|switch|checkout|branch)\s+([A-Za-z0-9][\w./-]{3,})")
SHA = re.compile(r"\b[0-9a-f]{7,12}\b")
MSG_KEYS = ("thread", "msg_id", "reply_to", "task_id")


def facts(steps) -> set[str]:
    """The concrete things a stretch of the conversation used: paths,
    branches, commits, and the ids of tasks, messages, versions and tests."""
    out = set()
    for s in steps:
        for p in s["parts"]:
            text = p.get("text", "") if p["kind"] == "text" else \
                json.dumps(p["input"]) + "\n" + p["output"][:4000]
            for m in PATH.finditer(text):
                out.add(m.group(1).lstrip("./"))
            for rx in IDS:
                out.update(rx.findall(text))
            if p["kind"] == "tool":
                for k in ("filePath", "path"):
                    v = p["input"].get(k)
                    if isinstance(v, str) and "/" in v:
                        out.add(v.split("/workspace/repos/a-team/")[-1].lstrip("./"))
                for k in MSG_KEYS:
                    v = p["input"].get(k)
                    if isinstance(v, str) and len(v) >= 8:
                        out.add(v)
                cmd = p["input"].get("command") if isinstance(p["input"].get("command"), str) else ""
                for m in BRANCH.finditer(cmd):
                    if not m.group(1).startswith("-"):
                        out.add(m.group(1))
                if cmd.startswith("git") or " git " in cmd:
                    out.update(x for x in SHA.findall(cmd) if not x.isdigit())
    return {f for f in out if len(f) >= 6}


def named(fact: str, text: str) -> bool:
    if fact in text:
        return True
    if "/" in fact:                    # a path may be named from the repository root or by its file
        tail = fact.rsplit("/", 1)[-1]
        return len(tail) >= 8 and tail in text
    return False


# --- methods -------------------------------------------------------------------------------

def tail_note(steps, n_text=6, n_tools=12) -> str:
    texts = [p["text"] for s in steps if s["role"] == "assistant" for p in s["parts"] if p["kind"] == "text"]
    tools = [p for s in steps for p in s["parts"] if p["kind"] == "tool"]
    lines = ["Recent notes:"] + [t[:1200] for t in texts[-n_text:]] + ["", "Recent calls:"]
    lines += [f"- {p['tool']} {json.dumps(p['input'])[:300]}" for p in tools[-n_tools:]]
    return "\n".join(lines)


def facts_note(steps) -> str:
    """A handover written by no model: what was touched, how often, and the
    last thing the agent said."""
    counts: dict[str, int] = {}
    for s in steps:
        for f in facts([s]):
            counts[f] = counts.get(f, 0) + 1
    top = sorted(counts, key=lambda f: (-counts[f], f))[:60]
    cmds = [p["input"].get("command") for s in steps for p in s["parts"]
            if p["kind"] == "tool" and isinstance(p["input"].get("command"), str)][-10:]
    last = next((p["text"] for s in reversed(steps) if s["role"] == "assistant"
                 for p in s["parts"] if p["kind"] == "text"), "")
    todos = next((p["input"] for s in reversed(steps) for p in s["parts"]
                  if p["kind"] == "tool" and p["tool"] == "todowrite"), None)
    return ("Things used, most often first: " + ", ".join(top) + "\n\nLast commands:\n"
            + "\n".join(f"- {c[:300]}" for c in cmds) + "\n\nLast said:\n" + last[:2000]
            + (f"\n\nTodo list:\n{json.dumps(todos)[:1500]}" if todos else ""))


class Endpoint:
    def __init__(self, base_url: str, key_env: str):
        self.base_url, self.key = base_url.rstrip("/"), os.environ.get(key_env, "")
        if not self.key:
            sys.exit(f"no key in ${key_env}")

    def chat(self, model: str, messages: list[dict], json_mode=False, max_tokens=3000) -> tuple[str, dict]:
        body = {"model": model, "messages": messages, "temperature": 0, "max_tokens": max_tokens,
                "usage": {"include": True}}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.key}",
                                              "X-Title": "a-team handover eval"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    doc = json.load(r)
                return doc["choices"][0]["message"]["content"] or "", doc.get("usage") or {}
            except Exception as e:  # noqa: BLE001 -- a flaky endpoint is retried, then reported
                err = e
                time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"{model}: {err}")


def as_conversation(steps) -> list[dict]:
    """The transcript as chat turns, so the conversation's own model writes
    its handover as if at the end of it (tool calls flattened to text)."""
    msgs, cur_role, buf = [], None, []
    for s in steps:
        role = "assistant" if s["role"] == "assistant" else "user"
        text = render([s])
        if not text:
            continue
        if role != cur_role and buf:
            msgs.append({"role": cur_role, "content": "\n\n".join(buf)})
            buf = []
        cur_role = role
        buf.append(text)
    if buf:
        msgs.append({"role": cur_role, "content": "\n\n".join(buf)})
    if msgs and msgs[0]["role"] != "user":
        msgs.insert(0, {"role": "user", "content": "(conversation start)"})
    return msgs


def write_handover(method: str, conv: dict, before, ep: Endpoint | None, args) -> tuple[str, float]:
    if method == "none":
        return "", 0.0
    if method == "tail":
        return tail_note(before), 0.0
    if method == "facts":
        return facts_note(before), 0.0
    if method == "self":
        model = (conv["model"] or "").removeprefix("openrouter/")
        msgs = as_conversation(before) + [{"role": "user", "content": HANDOVER_PROMPT}]
        if msgs[-2]["role"] == "user":
            msgs[-2]["content"] += "\n\n" + HANDOVER_PROMPT
            msgs.pop()
        text, usage = ep.chat(model, msgs)
        return text, float(usage.get("cost") or 0)
    if method in ("flash", "summarizer"):
        model = args.flash if method == "flash" else args.summarizer
        prompt = SUMMARIZER_PROMPT.format(instructions=HANDOVER_PROMPT.replace("Your conversation", "The conversation")
                                          .replace("your next self", "the agent"),
                                          transcript=render(before))
        text, usage = ep.chat(model, [{"role": "user", "content": prompt}])
        return text, float(usage.get("cost") or 0)
    if method == "facts+flash":
        a, ca = write_handover("facts", conv, before, ep, args)
        b, cb = write_handover("flash", conv, before, ep, args)
        return b + "\n\n" + a, ca + cb
    raise SystemExit(f"unknown method {method}")


def judge(ep: Endpoint, model: str, note: str, after) -> tuple[dict, float]:
    text, usage = ep.chat(model, [{"role": "user", "content": JUDGE_PROMPT.format(
        handover=note or "(no note)", after=render(after, 600)[:60000])}], json_mode=True, max_tokens=400)
    try:
        doc = json.loads(text[text.find("{"): text.rfind("}") + 1])
    except ValueError:
        doc = {}
    return doc, float(usage.get("cost") or 0)


# --- commands ------------------------------------------------------------------------------

def run(args) -> None:
    methods = args.methods.split(",")
    ep = Endpoint(args.base_url, args.key_env) if set(methods) - {"none", "tail", "facts"} or args.judge else None
    done = set()
    out = Path(args.out)
    if out.exists():
        for l in out.read_text().splitlines():
            r = json.loads(l)
            done.add((r["conversation"], r["cut"], r["method"]))
    for path in args.exports:
        conv = load(path)
        span = cut_at(conv, args.cut, args.after)
        if not span:
            print(f"{conv['id']}: never reaches {args.cut:,} with room after; skipped", file=sys.stderr)
            continue
        c, end = span
        before, after = conv["steps"][:c], conv["steps"][c:end]
        need = facts(after) & facts(before)
        for method in methods:
            if (conv["id"], args.cut, method) in done:
                continue
            t0 = time.time()
            try:
                note, cost = write_handover(method, conv, before, ep, args)
            except Exception as e:  # noqa: BLE001
                print(f"{conv['id']} {method}: {e}", file=sys.stderr)
                continue
            hit = sorted(f for f in need if named(f, note))
            row = {"conversation": conv["id"], "model": conv["model"], "cut": args.cut,
                   "ctx_at_cut": conv["steps"][c - 1]["ctx"], "method": method,
                   "need": len(need), "hit": len(hit), "recall": round(len(hit) / len(need), 3) if need else None,
                   "missed": sorted(need - set(hit))[:30], "chars": len(note),
                   "cost": round(cost, 5), "seconds": round(time.time() - t0, 1)}
            if args.judge:
                verdict, jc = judge(ep, args.judge, note, after)
                row.update(judge=verdict.get("score"), judge_missing=verdict.get("missing"),
                           cost=round(cost + jc, 5))
            if args.keep_notes:
                row["note"] = note
            with out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"{conv['id'][:16]} {method:<11} recall {row['recall']} ({len(hit)}/{len(need)}) "
                  f"judge {row.get('judge')} {len(note):>6} chars ${row['cost']:.4f}", flush=True)


def report(args) -> None:
    rows = [json.loads(l) for l in Path(args.results).read_text().splitlines()]
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["method"], []).append(r)
    print(f"{'method':<12} {'n':>3} {'recall':>7} {'judge':>6} {'chars':>7} {'cost':>8}")
    for m, rs in sorted(by.items(), key=lambda x: -sum((r["recall"] or 0) for r in x[1]) / len(x[1])):
        rec = [r["recall"] for r in rs if r["recall"] is not None]
        jud = [r["judge"] for r in rs if isinstance(r.get("judge"), (int, float))]
        print(f"{m:<12} {len(rs):>3} {sum(rec) / len(rec) if rec else 0:>7.2f} "
              f"{(sum(jud) / len(jud)) if jud else float('nan'):>6.2f} "
              f"{sum(r['chars'] for r in rs) // len(rs):>7} {sum(r['cost'] for r in rs) / len(rs):>8.4f}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("exports", nargs="+")
    r.add_argument("--methods", default="none,tail,facts,self,flash")
    r.add_argument("--cut", type=int, default=100_000)
    r.add_argument("--after", type=int, default=60, help="assistant steps after the cut that count")
    r.add_argument("--out", default="handover_results.jsonl")
    r.add_argument("--base-url", default="https://openrouter.ai/api/v1")
    r.add_argument("--key-env", default="OPENROUTER_API_KEY")
    r.add_argument("--flash", default="deepseek/deepseek-v4.1-flash")
    r.add_argument("--summarizer", default="google/gemini-3.8-flash")
    r.add_argument("--judge", default=None, help="a judge model from another vendor, e.g. openai/gpt-6.2-sol")
    r.add_argument("--keep-notes", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("results")
    a = ap.parse_args(argv)
    (run if a.cmd == "run" else report)(a)


if __name__ == "__main__":
    main()
