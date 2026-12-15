"""One file that says how a host runs its team's supervisor.

    ATEAM_HOST_CONFIG=/etc/myhost/a-team.json python -m ateam.supervisor --daemon

Downstream (ask #22) started the supervisor from a wrapper that exported a
dozen variables first. This is that wrapper as data, with the keys the
roster's "supervisor" block already uses rather than a third set of names:

    {"runner": "ateam.runner_host:HostRunner", "runner_config": {...},
     "manager": "lead", "launch": [...], "inbox_pull": true,
     "max_hops": 48,
     "paths": {"team_dir": "/srv/team", "teams_root": "/srv/teams",
               "durable_dir": "/srv/durable", "signal_dir": "/srv/signals",
               "audit_log": "/srv/audit.jsonl"},
     "env": {"ATEAM_MODEL_CHECK": "0"}}

The supervisor keys are merged over the roster's block, the file winning.
`paths` and `env` set the process's environment where it is not already set
(an explicit variable at launch still wins), before anything reads it.
`max_hops` is the default for --max-hops.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

SUPERVISOR_KEYS = ("runner", "runner_config", "manager", "launch", "inbox_pull")
PATHS = {"team_dir": "ATEAM_TEAM_DIR", "teams_root": "ATEAM_TEAMS_ROOT",
         "durable_dir": "ATEAM_DURABLE_DIR", "signal_dir": "ATEAM_SIGNAL_DIR",
         "audit_log": "ATEAM_AUDIT_LOG"}


class HostConfigError(ValueError):
    pass


def load() -> dict:
    path = os.environ.get("ATEAM_HOST_CONFIG", "").strip()
    if not path:
        return {}
    try:
        doc = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise HostConfigError(f"ATEAM_HOST_CONFIG {path}: {e}") from None
    if not isinstance(doc, dict):
        raise HostConfigError(f"ATEAM_HOST_CONFIG {path}: not a JSON object")
    return doc


def apply_env(doc: dict | None = None) -> dict:
    """Set what the file's `paths` and `env` say, where the environment does
    not already. Returns the file."""
    doc = load() if doc is None else doc
    for key, var in PATHS.items():
        v = (doc.get("paths") or {}).get(key)
        if v:
            os.environ.setdefault(var, str(Path(str(v)).expanduser()))
    for k, v in (doc.get("env") or {}).items():
        os.environ.setdefault(str(k), str(v))
    return doc


def supervisor_block(roster_block: dict | None) -> dict:
    """The roster's "supervisor" block with the file's keys over it."""
    out = dict(roster_block or {})
    try:
        doc = load()
    except HostConfigError:
        return out
    out.update({k: doc[k] for k in SUPERVISOR_KEYS if k in doc})
    return out
