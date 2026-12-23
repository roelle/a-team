"""How much of a model's quota is left, and what it costs: what each runner
knows, kept where the app, list_models and a downstream host can read it.

A model listing is [{"id", "label"}]; these optional fields are added where
something is known, and a runner or host that sets one itself is not
overwritten:

    remaining   0-1, the fraction left of the tightest limit that applies
    resets_at   when that limit resets, ISO 8601 with its offset
    window      which limit that is ("five_hour", "seven_day", "primary"...)
    status      "allowed", "allowed_warning" or "rejected", when the runtime says
    credits     a prepaid balance, as the runtime reports it (a string)
    cost        {"input", "output"}: USD per million tokens, from
                config.PRICING. On a subscription it is what the tokens would
                cost on the API, not what is billed.

Runners report what they see during turns with note(): the Claude runner its
CLI's rate-limit events (a subscription's five-hour and weekly limits), the
Codex runner the app-server's account limits and credits. Where turns show
nothing, a runtime can be asked: poll() runs a command (`agy usage --json`, a
host's `quota` verb, or the roster's "quota": {"command": [argv]}) and
records what it prints; see parse(). Where nothing says, only `cost` is
filled, where the model is priced. A host runner can also call
Runner.note_quota from its adapter, or put the fields on its config's
"models" entries. Models that share a limit are ateam.pools.

A model that refused a turn for capacity (a 429, a 503) is cooling down
for a while when the roster names models to fall back to: `cool()` records
it in <team_dir>/cooldowns.json, a runner resolving an agent's model skips
it until then (see Runner.resolved_model), and `for_model` reports it as
"cooling_until".

Kept in <team_dir>/quota.json: per account (the runner's label), each limit
as last seen and the models seen running on it. A limit whose reset time has
passed is dropped: it has reset, and how much is left is unknown again.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

FILE = "quota.json"
COOLDOWNS = "cooldowns.json"
#: Below this fraction left, the app marks an agent's model as low.
LOW = 0.2


def _path(team_dir) -> Path:
    return Path(team_dir) / FILE


def _load(team_dir) -> dict:
    try:
        doc = json.loads(_path(team_dir).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def iso(t) -> str | None:
    """A reset time as ISO 8601, from epoch seconds (or milliseconds) or a
    string already in that form."""
    if t is None or t == "":
        return None
    if isinstance(t, str):
        try:
            t = float(t)
        except ValueError:
            return t
    t = float(t)
    if t > 1e11:                    # milliseconds
        t /= 1000
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")


def _epoch(s) -> float | None:
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except (TypeError, ValueError):
        return None


def note(team_dir, account: str, model: str | None, window: str, *,
         remaining: float | None = None, resets_at=None, status: str | None = None,
         applies: str | None = None, credits: str | None = None,
         models: list[str] | None = None, whole: bool = False) -> None:
    """Record a limit as seen now. `account`: whose quota (the runner's
    label). `model`: the model that was running, so the limit is shown on
    it. `applies`: the limit is only for models whose id contains this
    ("opus"); None, for every model on the account. `models`: it is for
    these, names with * and ?, whether seen running or not. `whole`: this is
    all there is to know of the limit, so nothing of the last sight is kept."""
    if not team_dir or not account:
        return
    from . import filelock
    path = _path(team_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with filelock.locked(path):
        doc = _load(team_dir)
        acct = doc.setdefault(account, {"models": [], "windows": {}})
        if model and model not in acct["models"]:
            acct["models"].append(model)
        if window:
            w = {k: v for k, v in {
                "remaining": None if remaining is None else round(max(0.0, min(1.0, float(remaining))), 4),
                "resets_at": iso(resets_at), "status": status, "applies": applies,
                "models": models,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S")}.items() if v is not None}
            acct["windows"][window] = w if whole else {**acct["windows"].get(window, {}), **w}
        if credits is not None:
            acct["credits"] = str(credits)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)


def for_model(team_dir, model: str | None, account: str | None = None) -> dict:
    """What is known of `model`'s quota: the tightest live limit of any
    account it was seen on (or of `account`, which lists it), with
    "remaining", "resets_at", "window", "status", "credits" as known.
    {} when nothing is."""
    if not model or not team_dir:
        return {}
    now = time.time()
    best, credits = None, None
    for name, acct in _load(team_dir).items():
        if not isinstance(acct, dict):
            continue
        on_it = name == account or model in (acct.get("models") or [])
        if on_it:
            credits = acct.get("credits", credits)
        for wname, w in (acct.get("windows") or {}).items():
            if not (on_it or w.get("models")) or not applies(w, model):
                continue
            end = _epoch(w.get("resets_at"))
            if end is not None and end <= now:
                continue
            left = w.get("remaining")
            if left is None and w.get("status") == "rejected":
                left = 0.0
            if left is None and w.get("status") != "allowed_warning":
                continue
            key = 1.0 if left is None else left
            if best is None or key < best[0]:
                best = (key, {"remaining": left, "resets_at": w.get("resets_at"),
                              "window": wname, "status": w.get("status")})
    out = {k: v for k, v in (best[1] if best else {}).items() if v is not None}
    if credits is not None:
        out["credits"] = credits
    from . import pools
    ends = [t for t in (cooling(team_dir, model), pools.blocked(team_dir, model)) if t]
    if ends:
        out["cooling_until"] = iso(max(ends))
    return out


def applies(limit: dict, model: str) -> bool:
    """Is this limit one of `model`'s, given that its account is?"""
    if limit.get("models"):
        low = model.lower()
        # A listing may say "neon-high" where the roster says "neon".
        return any(fnmatch.fnmatchcase(low, m.lower()) or m.lower().startswith(low + "-")
                   for m in limit["models"])
    return not limit.get("applies") or limit["applies"] in model


def limits(team_dir) -> list[dict]:
    """Every limit on record: {"account", "window", "remaining" (0 when it
    refused), "resets" and "read" (epoch seconds or None), "seen" (the models
    seen on the account), "models", "applies"}."""
    out = []
    for name, acct in _load(team_dir).items():
        if not isinstance(acct, dict):
            continue
        for wname, w in (acct.get("windows") or {}).items():
            left = w.get("remaining")
            if w.get("status") == "rejected":
                left = 0.0
            out.append({"account": name, "window": wname, "remaining": left,
                        "resets": _epoch(w.get("resets_at")), "read": _epoch(w.get("ts")),
                        "seen": list(acct.get("models") or []), "models": w.get("models"),
                        "applies": w.get("applies")})
    return out


# --- asking a runtime --------------------------------------------------------------

def parse(doc, listed: list[dict] | None = None) -> list[dict]:
    """What a usage command printed, as limits to note: [{"window",
    "remaining", "resets_at", "models"}]. Two shapes are read:

    - a list, or {"limits": [...]}, of those objects themselves. "remaining"
      is 0-1, or "used" is; "models" is names with * and ?, and without it
      the limit is every model's on the account.
    - `agy usage --json`: groups of models, each with its buckets. The groups
      name models as the CLI lists them ("Gemini Neon"), so `listed`, the
      runner's listing, turns those into ids."""
    if isinstance(doc, dict):
        data = (doc.get("command") or {}).get("data") if isinstance(doc.get("command"), dict) else None
        groups = (data or doc).get("groups")
        if isinstance(groups, list):
            return [x for g in groups if isinstance(g, dict) for x in _group(g, listed or [])]
        doc = doc.get("limits")
    out = []
    for x in doc if isinstance(doc, list) else []:
        if not isinstance(x, dict):
            continue
        left = _fraction(x.get("remaining"))
        if left is None and _fraction(x.get("used")) is not None:
            left = 1 - _fraction(x["used"])
        window = str(x.get("window") or x.get("id") or x.get("name") or "").strip()
        models = [x["models"]] if isinstance(x.get("models"), str) else x.get("models")
        if window and (left is not None or x.get("status")):
            out.append({"window": window, "remaining": left, "resets_at": x.get("resets_at"),
                        "status": x.get("status"), "models": [str(m) for m in models or []] or None})
    return out


def _fraction(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _group(g: dict, listed: list[dict]) -> list[dict]:
    names = str(g.get("description") or "").partition(":")[2] or str(g.get("name") or "")
    names = {n.strip().lower() for n in names.split(",") if n.strip()}
    plain = lambda t: re.sub(r"\s*\([^)]*\)\s*$", "", str(t or "")).strip().lower()   # noqa: E731
    # "Orchestrator (Neon)" is a name with brackets; "Gemini Neon (High)" one
    # with its effort in them.
    ids = [m["id"] for m in listed if str(m.get("label") or "").strip().lower() in names
           or plain(m.get("label")) in names]
    return [{"window": str(b.get("id") or f"{g.get('name')} {b.get('window')}"),
             "remaining": _fraction(b.get("remaining_fraction")), "resets_at": b.get("reset_time"),
             "status": None, "models": ids or [f"({g.get('name') or 'no name'})"]}
            for b in g.get("buckets") or [] if isinstance(b, dict) and _fraction(b.get("remaining_fraction")) is not None]


def run(argv: list[str], timeout: float = 60, env: dict | None = None):
    """The JSON a usage command prints, or None if it failed."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env,
                           stdin=subprocess.DEVNULL)
        return json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def command(team_dir) -> tuple[list[str] | None, float]:
    """The roster's own usage command, if it names one, and how often to ask."""
    try:
        raw = json.loads((Path(team_dir) / "roster.json").read_text(encoding="utf-8")).get("quota")
    except (OSError, ValueError, AttributeError):
        raw = None
    raw = raw if isinstance(raw, dict) else {}
    argv, every = raw.get("command"), _fraction(raw.get("every"))
    ok = isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)
    return (argv if ok else None), max(30.0, every or 300.0)


def poll(team_dir, runner) -> int | None:
    """Ask what is left, and record it: with the roster's command, else as
    the runner knows how (Runner.read_quota). How many limits it told of, or
    None if there is nothing to ask or it did not answer."""
    argv, _ = command(team_dir)
    doc = run(argv) if argv else runner.read_quota()
    if doc is None:
        return None
    from . import runner as runner_lib
    try:
        listed = runner_lib.list_models(team_dir=team_dir) or []
    except Exception:
        listed = []
    found = parse(doc, listed)
    for x in found:
        note(team_dir, f"{runner.label} usage", None, x["window"], remaining=x["remaining"],
             resets_at=x["resets_at"], status=x["status"], models=x["models"] or ["*"], whole=True)
    return len(found)


def cool(team_dir, model: str, seconds: float, why: str = "") -> None:
    """`model` refused a turn for capacity: skip it for `seconds`."""
    if not team_dir or not model:
        return
    from . import filelock
    path = Path(team_dir) / COOLDOWNS
    with filelock.locked(path):
        doc = cooldowns(team_dir)
        doc[model] = {"until": round(time.time() + max(0.0, seconds)),
                      "why": (why or "")[:300], "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)


def cooldowns(team_dir) -> dict:
    """{model: {"until", "why", "ts"}} for models still cooling down."""
    try:
        doc = json.loads((Path(team_dir) / COOLDOWNS).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    now = time.time()
    return {m: c for m, c in (doc.items() if isinstance(doc, dict) else [])
            if isinstance(c, dict) and (c.get("until") or 0) > now}


def cooling(team_dir, model: str | None) -> float | None:
    """When `model`'s cool-down ends (epoch seconds), or None if it is not cooling."""
    c = cooldowns(team_dir).get(model or "") if team_dir and model else None
    return c["until"] if c else None


def cost(model: str | None) -> dict | None:
    from . import config as cfg
    price = cfg.PRICING.get(model or "")
    return {"input": price[0], "output": price[1]} if price else None


def annotate(models: list[dict] | None, team_dir=None, account: str | None = None) -> list[dict] | None:
    """`models` with what is known of each one's quota and cost added,
    leaving whatever a runner already set."""
    if models is None:
        return None
    out = []
    for m in models:
        extra = dict(for_model(team_dir, m.get("id"), account)) if team_dir else {}
        c = cost(m.get("id"))
        if c:
            extra["cost"] = c
        out.append({**extra, **m})
    return out


def low(q: dict, threshold: float = LOW) -> bool:
    """Is this quota low: under `threshold` left, refused, or cooling down?"""
    left = q.get("remaining")
    return (q.get("status") == "rejected" or bool(q.get("cooling_until"))
            or (left is not None and left < threshold))
