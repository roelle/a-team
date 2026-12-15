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
     "turn": {"user": {"path": "type", "equals": "user"},   # optional: lines since
              "sum": ["output_tokens"]},                  # the last user input,
                                                          # these fields summed
     "stop_allow_json": true,
     "step_envelope": {"injectSteps": [{"ephemeralMessage": {"content": "{text}"}}]},
     "parents": {"keys": ["parentSessionId", "rootSessionId"],
                 "file": "~/.myhost/sessions/{conversation}/meta.json",
                 "paths": ["parent.id", "root"]},
     "allow_json": true,
     "exit_zero": false}

- ateam.hook_stop fills the token counts and model a Stop payload lacks from
  the conversation's transcript: the newest file the pattern matches, its
  last JSON line (or the whole file), the dotted paths. With "turn", a turn
  is the lines since the last user input (a line whose `path` equals
  `equals`, or is one of `in`): the fields named in "sum" are added up over
  all of them -- a multi-step response writes one line per step -- and the
  rest come from the turn's last line that has them. "stop_allow_json": true
  makes hook_stop print {"decision": "allow"} for a host that wants an
  answer.
- ateam.hook_step answers a model call with "step_envelope" when it is set:
  any JSON, in which every string "{text}" is replaced by the note. The
  default is agy's {"injectSteps": [{"systemMessage": {"systemMessage":
  "{text}"}}]}.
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


def _lines(pattern: str, conversation: str) -> list:
    """Every JSON line of the newest transcript file the pattern matches."""
    if "/" in conversation or conversation.startswith("."):
        return []
    files = sorted(glob.glob(os.path.expanduser(pattern.replace("{conversation}", conversation))),
                   key=lambda f: os.path.getmtime(f))
    if not files:
        return []
    try:
        text = Path(files[-1]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _is_user(line, rule: dict) -> bool:
    v = dig(line, rule.get("path", "")) if rule.get("path") else None
    if "equals" in rule:
        return v == rule["equals"]
    return v in (rule.get("in") or [])


def transcript_fields(preset: dict, conversation: str) -> dict:
    """{token field: int, "model": str} from the host's transcript."""
    t = preset.get("transcript") or {}
    if not t.get("path") or not conversation:
        return {}
    turn = preset.get("turn") or t.get("turn")
    if isinstance(turn, dict) and isinstance(turn.get("user"), dict) and t.get("line") != "json":
        return _turn_fields(t, turn, _lines(t["path"], conversation))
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


def _turn_fields(t: dict, turn: dict, lines: list) -> dict:
    """The fields over the turn: the lines after the last user input. Fields
    in turn["sum"] are added up over its steps; the others, and the model,
    come from the latest line that has them."""
    start = max((i for i, ln in enumerate(lines) if _is_user(ln, turn["user"])), default=-1)
    steps = lines[start + 1:]
    summed = set(turn.get("sum") or [])
    out: dict = {}
    for field, path in (t.get("tokens") or {}).items():
        vals = [v for v in (dig(ln, path) for ln in steps)
                if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if vals:
            out[field] = int(sum(vals)) if field in summed else int(vals[-1])
    if t.get("model"):
        model = next((m for m in (dig(ln, t["model"]) for ln in reversed(steps))
                      if isinstance(m, str) and m.strip()), None)
        if model:
            out["model"] = model.strip()
    return out


DEFAULT_ENVELOPE = {"injectSteps": [{"systemMessage": {"systemMessage": "{text}"}}]}


def envelope(preset: dict, text: str):
    """How hook_step hands a note to the host: the preset's "step_envelope"
    (any JSON; every "{text}" string becomes the note), else agy's."""
    shape = preset.get("step_envelope")
    shape = shape if isinstance(shape, (dict, list)) else DEFAULT_ENVELOPE

    def fill(x):
        if isinstance(x, str):
            return x.replace("{text}", text)
        if isinstance(x, list):
            return [fill(v) for v in x]
        if isinstance(x, dict):
            return {k: fill(v) for k, v in x.items()}
        return x
    return fill(shape)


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
