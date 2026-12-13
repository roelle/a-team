"""What a memory says about itself, in the lines at its head.

A memory's text can open with lines that are not its lesson but about it,
under the provenance (When, Why):

    - Triggers: Bash(kubectl *)     the calls it comes up before (ateam.triggers)
    - Pinned: yes                   shown, short, on every wake
    - Kind: principle               a rule of conduct, not a fact or a recipe

They are kept in the text, so every memory store carries them and the agent
and the operator see and edit them where they see and edit the memory.

## Pinned

Asked for by a team whose core principles were filtered out by recall: the
judge is told to choose none unless one clearly applies, and in one agent's
hour of writing documents, 5 of 6 wakes showed nothing, with both of its
memories about how to communicate in the pool every time. A pinned memory
is not judged: it is shown on every wake, ahead of what recall picks, cut to
a few hundred characters with read_memory for the rest. At most
`PIN_MAX` per agent (the roster's "memory_pinned_max"), or it becomes the
brief nobody reads.

## Kind

A principle ("answer the operator in the thread they wrote in") applies to
messages that share no words with it, and a judge tuned to turn away
decoys turned it away too. Recall judges principles on their own bar, with
their own count (ateam.recall); "detail" is everything else, and the
default.
"""
from __future__ import annotations

import re

KINDS = ("principle", "detail")
PIN_MAX = 5
SHORT = 300
_LINE = re.compile(r"^\s*-?\s*(pinned|kind)\s*:\s*(.*)$", re.IGNORECASE)
_HEAD_LINES = 12
_YES = {"yes", "true", "1", "on", "y"}


def _values(text: str) -> dict[str, str]:
    out = {}
    for line in (text or "").splitlines()[:_HEAD_LINES]:
        m = _LINE.match(line)
        if m:
            out.setdefault(m.group(1).lower(), m.group(2).strip().lower())
    return out


def pinned(text: str) -> bool:
    return _values(text).get("pinned") in _YES


def kind(text: str) -> str:
    k = _values(text).get("kind")
    return k if k in KINDS else "detail"


def is_line(line: str) -> bool:
    """A Pinned or Kind line: not part of the lesson."""
    return bool(_LINE.match(line))


def strip(text: str) -> str:
    """`text` without its Pinned and Kind lines."""
    lines = (text or "").splitlines()
    return "\n".join(l for i, l in enumerate(lines)
                     if not (i < _HEAD_LINES and _LINE.match(l))).strip("\n")


def compose(content: str, pin: bool = False, kind_: str = "detail") -> str:
    """`content` carrying these as its first lines, and nothing it had."""
    body = strip(content).strip()
    head = (["- Pinned: yes"] if pin else []) + (
        [f"- Kind: {kind_}"] if kind_ in KINDS and kind_ != "detail" else [])
    return "\n".join(head) + "\n\n" + body if head else body


def parse_kind(raw) -> str | None:
    """A kind from a tool or the operator, or None for one that is not."""
    k = str(raw or "").strip().lower()
    return k if k in KINDS else None


def parse_pin(raw) -> bool:
    return raw is True or str(raw).strip().lower() in _YES


def short(body: str, name: str, limit: int = SHORT) -> str:
    one = " ".join((body or "").split())
    return one if len(one) <= limit else one[:limit].rstrip() + f"… [read_memory('{name}')]"


def pin_max(team_dir) -> int:
    try:
        import json
        from pathlib import Path
        doc = json.loads((Path(team_dir) / "roster.json").read_text(encoding="utf-8"))
        v = doc.get("memory_pinned_max", PIN_MAX)
        return int(v) if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else PIN_MAX
    except Exception:
        return PIN_MAX


def all_pinned(store) -> list[dict]:
    """[{name, description, body}] for the store's pinned memories."""
    from .memory import extract_provenance
    out = []
    for e in store.index():
        raw = store.read(e.name) or ""
        if pinned(raw):
            out.append({"name": e.name, "description": e.description,
                        "body": extract_provenance(raw)[2]})
    return out


def wake_block(team_dir, agent: str) -> str:
    """The pinned memories, short, for a wake; "" when there are none.
    Never raises."""
    try:
        from . import memory_log
        store = memory_log.open_store(team_dir, agent)
        try:
            pins = all_pinned(store)
        finally:
            store.close()
    except Exception:
        return ""
    if not pins:
        return ""
    return ("[Pinned: what you keep in front of you on every wake]\n"
            + "\n".join(f"- {p['name']}: {short(p['body'], p['name'])}" for p in pins))


def reference_like(body: str) -> str | None:
    """Why a memory reads like reference material (a recipe, a table, a
    long how-to) better kept in a shared note, or None. A team's 2,420
    saves crowded its principles out with such."""
    text = body or ""
    lines = text.splitlines()
    if sum(1 for l in lines if l.lstrip().startswith("|")) >= 3 and "---" in text:
        return "a table"
    steps = sum(1 for l in lines if re.match(r"\s*(\d+[.)]|[-*])\s", l))
    if steps >= 10:
        return f"{steps} steps or items"
    code = sum(1 for l in lines if l.startswith("    ")) + sum(
        len(b.splitlines()) for b in re.findall(r"```.*?```", text, re.S))
    if code >= 20:
        return "a long code listing"
    if len(text) > 2500:
        return f"{len(text):,} characters"
    return None
