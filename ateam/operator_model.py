"""A pluggable model of the operator, scoring drafts before they are sent.

Downstream (ask #24) is building an operator simulator: something that reads
what an agent is about to send the operator and says how the operator will
take it. The simulator and its hill-climbing are theirs; this is the seam
and the record it needs:

    "operator_model": {"command": ["python3", "/srv/sim/score.py"],
                       "hold_below": 0.4, "timeout": 30}

Before an agent's message to the operator (send_to_teammate to "user", or a
channel post that mentions them) goes out, the command gets JSON on stdin --
{"agent", "message", "predicted", "channel", "thread"} -- and prints JSON:
{"score": 0.0-1.0, "note": "..."} and, if it wants the draft held,
"hold": true. A draft held (by "hold", or by a score under "hold_below") is
refused once with the note, as a memory trigger holds a call, and the same
draft sent again goes through. Every score is a "scored" row in
predictions.jsonl next to the agent's own "predicted" line, keyed by the
message id. A command that fails, times out or prints no score is a
`validator_error` event, and the message goes out unscored.

The other half is what the operator says: predictions.record_feedback
writes a correction and its stated reason as a "feedback" row, kept apart
from what the operator writes in conversation (the "paired" rows), and the
app's thumbs-down on a message writes one.
"""
from __future__ import annotations

import json
import subprocess

TIMEOUT_S = 30


def config(team_dir) -> dict | None:
    from . import policy
    raw = policy.load_roster(team_dir).get("operator_model")
    if not isinstance(raw, dict) or not isinstance(raw.get("command"), list) or not raw["command"]:
        return None
    return raw


def score(team_dir, agent: str, message: str, predicted: str | None = None,
          channel: str | None = None, thread: str | None = None) -> dict | None:
    """{"score", "note", "hold"} from the operator model for this draft, or
    None when there is none or it gave no score."""
    cfg = config(team_dir)
    if cfg is None:
        return None
    payload = {"agent": agent, "message": message, "predicted": predicted,
               "channel": channel, "thread": thread}
    try:
        r = subprocess.run([str(a) for a in cfg["command"]], input=json.dumps(payload),
                           capture_output=True, text=True,
                           timeout=float(cfg.get("timeout", TIMEOUT_S)))
        doc = json.loads((r.stdout or "").strip() or "{}") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        doc, err = None, str(e)
    else:
        err = f"exit {r.returncode}: {(r.stderr or '')[:200]}" if r.returncode else "no score printed"
    if not isinstance(doc, dict) or not isinstance(doc.get("score"), (int, float)):
        from . import gate
        gate._record(team_dir, "validator_error", agent=agent, tool="operator_model", error=err[:300])
        return None
    below = cfg.get("hold_below")
    hold = bool(doc.get("hold")) or (isinstance(below, (int, float)) and doc["score"] < below)
    return {"score": float(doc["score"]), "note": str(doc.get("note") or "").strip(), "hold": hold}


def held(team_dir, agent: str, message: str, result: dict | None) -> str | None:
    """The hold for a draft the model wants held, once; None to send it."""
    if not result or not result.get("hold"):
        return None
    from . import gate
    if gate._held_before(team_dir, agent, gate._key(agent, "to_operator", {"m": message})):
        return None
    return (f"[held: this message to the operator did not go out. The team's model of "
            f"them scored it {result['score']:.2f}"
            + (f": {result['note']}" if result.get("note") else "")
            + ". Send it again, changed if that is right; that one goes out]")


def log(team_dir, msg_id: str | None, agent: str, result: dict | None) -> None:
    if not result or not msg_id:
        return
    from . import predictions
    predictions._append(team_dir, {"event": "scored", "msg_id": msg_id, "author": agent,
                                   "score": result["score"], "note": result.get("note") or "",
                                   "by": "operator_model", "ts": predictions._stamp()})
