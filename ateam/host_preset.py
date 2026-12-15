"""What a host's own files say, named in data rather than code.

    ATEAM_HOST_PRESET=/path/to/myhost.json

Hosts differ in where they keep a turn's usage and how a subagent's call
names its parent, and downstream (ask #25, ~195 lines of their adapter)
taught the stock hooks their host's shapes in code. A preset is that
knowledge as a JSON file the host's adapter ships:

    {"transcript": {"path": "~/.myhost/sessions/{conversation}/*.jsonl",
                    "line": "last",                  # or "json": the whole file
                    "tokens": {"input_tokens": "usage.input",
                               "output_tokens": "usage.output",
                               "context_tokens": "usage.context_window_used"},
                    "model": "model.id"},
     "parents": {"keys": ["parentSessionId", "rootSessionId"],
                 "file": "~/.myhost/sessions/{conversation}/meta.json",
                 "paths": ["parent.id", "root"]},
     "allow_json": true,
     "exit_zero": false}

- ateam.hook_stop fills the token counts and model a Stop payload lacks from
  the conversation's transcript: the newest file the pattern matches, its
  last JSON line (or the whole file), the dotted paths.
- ateam.hook_pre_tool_use, for a call whose conversation is not the team's,
  follows the parent and root ids -- payload keys, then the file -- to an
  agent's conversation, so a subagent's call is its parent agent's.
- "allow_json": false prints nothing on an allowed call; "exit_zero": true
  answers a refused one with exit 0 and the JSON deny, for a host that
  takes any other exit as a broken hook.

Without a preset nothing changes, except that the common parent and root
keys (PARENT_KEYS) are followed anyway.
"""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path

PARENT_KEYS = ("parent_conversation_id", "parentConversationId", "parent_session_id",
               "parentSessionId", "root_conversation_id", "rootConversationId",
               "root_session_id", "rootSessionId")


def load() -> dict:
    path = os.environ.get("ATEAM_HOST_PRESET", "").strip()
    if not path:
        return {}
    try:
        doc = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def dig(doc, path: str):
    """`doc` at a dotted path ("usage.input", "items.0.id"), or None."""
    cur = doc
    for part in str(path).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _read(pattern: str, conversation: str, whole: bool):
    if "/" in conversation or conversation.startswith("."):
        return None
    files = sorted(glob.glob(os.path.expanduser(pattern.replace("{conversation}", conversation))),
                   key=lambda f: os.path.getmtime(f))
    if not files:
        return None
    try:
        text = Path(files[-1]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if whole:
        try:
            return json.loads(text)
        except ValueError:
            return None
    for line in reversed(text.splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return None


def transcript_fields(preset: dict, conversation: str) -> dict:
    """{token field: int, "model": str} from the host's transcript."""
    t = preset.get("transcript") or {}
    if not t.get("path") or not conversation:
        return {}
    doc = _read(t["path"], conversation, t.get("line") == "json")
    if doc is None:
        return {}
    out = {}
    for field, path in (t.get("tokens") or {}).items():
        v = dig(doc, path)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[field] = int(v)
    model = dig(doc, t["model"]) if t.get("model") else None
    if isinstance(model, str) and model.strip():
        out["model"] = model.strip()
    return out


def parent_ids(preset: dict, payload: dict, conversation: str | None) -> list[str]:
    """The conversations this call's conversation was started under, nearest
    first: from the payload, then from the host's files."""
    p = preset.get("parents") or {}
    keys = list(p.get("keys") or []) + [k for k in PARENT_KEYS if k not in (p.get("keys") or [])]
    out = [str(payload[k]) for k in keys if payload.get(k)]
    if p.get("file") and conversation:
        doc = _read(p["file"], conversation, True)
        for path in p.get("paths") or []:
            v = dig(doc, path) if doc is not None else None
            if isinstance(v, (str, int)) and str(v):
                out.append(str(v))
    return list(dict.fromkeys(out))
