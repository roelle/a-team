"""Side by side: one agent, one real task, on different harnesses and models.

Each task is a change the maintainers' own team already made to a-team,
started again from the code before it (bench/sbs/tasks.json). The tests that
shipped with the change are kept from the agent and graded after: a run
passes when those tests and the whole suite pass. A run is one agent with
nobody to review it, so this measures the harness and the model, not the
team.

    python bench/sbs/sbs.py run --task escalation --arm oc-flash [--arm ...]
    python bench/sbs/sbs.py report

Cost is what OpenRouter billed the key during the run (its /key usage
before and after), less what the maintainers' team spent in the same
minutes, read from that team's own turn records. Steps are the tool calls
the run made; context is the largest the runner reported.

Runs one at a time: the cost of a run is the key's change over its
minutes, so two at once would be indistinguishable.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SBS_ROOT", Path.home() / "workspace" / "bench" / "sbs"))
SOURCES = ROOT / "sources"          # <commit>.tar: the repository at a commit (git archive)
HIDDEN = ROOT / "hidden"            # <commit>/<path>: the tests the agent does not see
RUNS = ROOT / "runs"
DONE_RUNS = ROOT / "done"           # graded runs, out of later agents' reach
VENV = ROOT / "venv"
RESULTS = ROOT / "results.jsonl"
THESEUS = Path(os.environ.get("SBS_THESEUS", Path.home() / "workspace" / "teams" / "theseus" / "team"))
OR = "openrouter/"
GATEWAY = {"base_url": "https://openrouter.ai/api", "token_env": "OPENROUTER_API_KEY"}
CODEX_PROVIDER = {"base_url": "https://openrouter.ai/api/v1", "env_key": "OPENROUTER_API_KEY"}

ARMS = {
    "oc-pro": {"runner": "acp", "model": OR + "deepseek/deepseek-v4-pro"},
    "oc-flash": {"runner": "acp", "model": OR + "deepseek/deepseek-v4.1-flash"},
    "oc-flash-ho": {"runner": "acp", "model": OR + "deepseek/deepseek-v4.1-flash",
                    "handover": {"at": 60_000, "hard": 120_000}},
    "oc-sonnet": {"runner": "acp", "model": OR + "anthropic/claude-sonnet-5.5"},
    "oc-sol": {"runner": "acp", "model": OR + "openai/gpt-6.2-sol"},
    "cc-sonnet": {"runner": "claude", "model": "anthropic/claude-sonnet-5.5"},
    "cx-sol": {"runner": "codex", "model": "openai/gpt-6.2-sol"},
}
MAX_WAKES = 3
TIMEOUT_S = 1800
DONE = "DONE"

BRIEF = """You are working alone on a change to a-team, a Python project, in {repo}. There is no reviewer: when you say you are done, the change is graded by tests you cannot see, and the whole suite must pass.

Run the tests with:
    cd {repo} && PYTHONPATH={repo} {python} -m pytest -q
(the whole suite takes about 4 minutes; run single files while you work). Do not push, do not use the network for anything but your model, and stay inside {repo}.

The change:

{spec}

When the change is complete and the suite passes, reply with DONE and two lines on what you changed."""
NUDGE = ("Continue. When the change is complete and the whole suite passes, reply with DONE and "
         "two lines on what you changed.")


def key_usage() -> float:
    req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={
        "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return float(json.load(r)["data"]["usage"])


def settled_usage(least: float = 30, most: float = 240) -> float:
    """The key's usage once it stops moving: OpenRouter's figure lags a run's
    last calls (seen: unchanged 20 s after a run that cost $0.11)."""
    time.sleep(least)
    last, t0 = key_usage(), time.monotonic()
    while time.monotonic() - t0 < most:
        time.sleep(20)
        cur = key_usage()
        if cur == last:
            return cur
        last = cur
    return last


def team_spend(team: Path, since: str, until: str) -> float:
    """What the maintainers' team spent between two times, from its records."""
    total = 0.0
    try:
        with (team / "events.jsonl").open() as f:
            for line in f:
                if '"turn"' not in line:
                    continue
                r = json.loads(line)
                if r.get("event") == "turn" and since <= str(r.get("ts")) <= until:
                    total += r.get("cost_usd") or 0
    except OSError:
        pass
    return total


_PRICES: dict = {}


def priced(model: str, turns: list[dict]) -> float | None:
    """The run's tokens at OpenRouter's list prices: a cross-check on the
    key's bill, and the only measure while other spending shares the key."""
    mid = model.removeprefix(OR)
    if not _PRICES:
        with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=30) as r:
            for m in json.load(r)["data"]:
                _PRICES[m["id"]] = {k: float(v) for k, v in (m.get("pricing") or {}).items()
                                    if isinstance(v, (str, int, float)) and str(v).replace(".", "", 1).isdigit()}
    p = _PRICES.get(mid)
    if not p:
        return None
    total = 0.0
    for t in turns:
        total += (t.get("input_tokens") or 0) * p.get("prompt", 0)
        total += (t.get("cache_read_tokens") or 0) * p.get("input_cache_read", p.get("prompt", 0))
        total += (t.get("output_tokens") or 0) * p.get("completion", 0)
    return round(total, 4)


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def checkout(task: dict, where: Path) -> None:
    """The repository at the task's base commit, with no later history."""
    where.mkdir(parents=True)
    with tarfile.open(SOURCES / f"{task['base']}.tar") as t:
        t.extractall(where, filter="data")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=bench", "-c", "user.email=bench@local", "commit", "-qm", "base"]):
        subprocess.run(["git", *args], cwd=where, check=True)


def runner_for(arm: dict, team: Path):
    if arm["runner"] == "acp":
        from ateam.runner_acp import AcpRunner
        cfg = {"agent": "opencode", "timeout": TIMEOUT_S}
        if arm.get("handover"):
            cfg["handover"] = arm["handover"]
        return AcpRunner(cfg)
    if arm["runner"] == "claude":
        from ateam.runner_claude import ClaudeRunner
        return ClaudeRunner({"timeout": TIMEOUT_S, "max_budget_usd": None})
    if arm["runner"] == "codex":
        from ateam.runner_codex import CodexRunner
        # Codex's own sandbox cannot start in the container; the container is it.
        return CodexRunner({"provider": CODEX_PROVIDER, "timeout": TIMEOUT_S,
                            "sandbox": "danger-full-access"})
    raise SystemExit(f"unknown runner {arm['runner']}")


def _pytest(repo: Path, *args) -> tuple[int, str, set[str]]:
    env = {**os.environ, "PYTHONPATH": str(repo)}
    for k in ("ATEAM_TEAM_DIR", "ATEAM_DURABLE_DIR"):
        env.pop(k, None)
    r = subprocess.run([str(VENV / "bin" / "python"), "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
                       cwd=repo, env=env, capture_output=True, text=True, timeout=1800)
    failed = {l.split()[1] for l in r.stdout.splitlines() if l.startswith(("FAILED ", "ERROR "))}
    return r.returncode, (r.stdout.strip().splitlines() or [""])[-1], failed


def base_failures(task: dict) -> set[str]:
    """What fails on the untouched base in this environment (here: Codex's
    sandbox tests, which cannot make a namespace in the container), hidden
    tests left out. A run is not charged with these."""
    cache = ROOT / "basefail" / f"{task['base']}.json"
    if cache.exists():
        return set(json.loads(cache.read_text()))
    tmp = ROOT / "basefail" / task["base"]
    shutil.rmtree(tmp, ignore_errors=True)
    with tarfile.open(SOURCES / f"{task['base']}.tar") as t:
        t.extractall(tmp, filter="data")
    _, _, failed = _pytest(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    cache.write_text(json.dumps(sorted(failed)))
    return failed


def grade(task: dict, repo: Path) -> dict:
    for path, commit in task["hidden"].items():
        shutil.copyfile(HIDDEN / commit / path, repo / path)
    hidden_exit, hidden, _ = _pytest(repo, *task["hidden_tests"])
    suite_exit, suite, failed = _pytest(repo)
    new = sorted(failed - base_failures(task))
    # A test that fails in the whole suite but passes twice alone is the
    # suite's flake, not the run's regression (seen: test_dispatch's
    # gives-up test, once in the suite, then twice alone).
    flaky = [t for t in new if all(_pytest(repo, t)[0] == 0 for _ in range(2))]
    new = [t for t in new if t not in flaky]
    return {"hidden_exit": hidden_exit, "hidden": hidden, "suite_exit": suite_exit, "suite": suite,
            "new_failures": new[:20], "flaky": flaky, "passed": hidden_exit == 0 and not new}


def run_one(task: dict, arm_name: str) -> dict:
    arm = ARMS[arm_name]
    name = f"{task['id']}--{arm_name}--{time.strftime('%m%d-%H%M%S')}"
    base = RUNS / name
    repo, team = base / "repo", base / "team"
    checkout(task, repo)
    (team / "inbox").mkdir(parents=True)
    agent = {"name": "coder", "role": "builds", "model": arm["model"]}
    if arm["runner"] == "claude":
        agent["gateway"] = GATEWAY
    deny = [str(p) for p in (Path.home() / "workspace" / "repos", Path.home() / "workspace" / "teams",
                             HIDDEN, DONE_RUNS, RESULTS, RUNS.parent / "handover")]
    (team / "roster.json").write_text(json.dumps({
        "workspaces": [str(repo)], "policy": {"refuse_paths": deny}, "agents": [agent]}))
    os.environ["ATEAM_TEAM_DIR"] = str(team)
    os.environ["ATEAM_DURABLE_DIR"] = str(team / "durable")     # no memories from other runs
    os.environ.pop("ATEAM_TEAMS_ROOT", None)
    runner = runner_for(arm, team)

    t0, start, before = time.monotonic(), now(), key_usage()
    replies, wakes = [], 0
    message = BRIEF.format(repo=repo, python=VENV / "bin" / "python", spec=task["spec"])
    while wakes < MAX_WAKES:
        wakes += 1
        (team / "inflight.json").write_text(json.dumps({"coder": {"ts": f"wake{wakes}", "msgs": []}}))
        try:
            reply = runner.wake("coder", message)
        except Exception as e:  # noqa: BLE001 -- a runner that throws is a failed wake
            reply = f"[error: {type(e).__name__}: {e}]"
        replies.append(reply[-600:])
        said_done = DONE in reply and not reply.startswith("[error")
        if said_done:
            break
        message = NUDGE
    minutes = round((time.monotonic() - t0) / 60, 1)
    end, after = now(), settled_usage()
    others = team_spend(THESEUS, start, end)

    said_done = locals().get("said_done", False)
    events = [json.loads(l) for l in (team / "events.jsonl").read_text().splitlines()] \
        if (team / "events.jsonl").exists() else []
    turns = [e for e in events if e.get("event") == "turn"]
    row = {"task": task["id"], "arm": arm_name, "model": arm["model"], "runner": arm["runner"],
           "run": name, "start": start, "minutes": minutes, "wakes": wakes,
           "done_said": said_done,
           "cost": round(after - before - others, 4), "key_delta": round(after - before, 4),
           "others": round(others, 4),
           "tool_calls": sum(1 for e in events if e.get("event") == "tool_call"),
           "max_context": max((t.get("context_tokens") or 0) for t in turns) if turns else None,
           "tokens": {k: sum((t.get(k) or 0) for t in turns)
                      for k in ("input_tokens", "cache_read_tokens", "output_tokens")},
           "harness_cost": round(sum((t.get("cost_usd") or 0) for t in turns), 4),
           "priced": priced(arm["model"], turns),
           # OpenCode reports what each step cost but only the last step's
           # tokens; Claude and Codex report every token but no price here.
           "handovers": sum(1 for e in events if e.get("event") == "handover"),
           "replies": replies}
    row.update(grade(task, repo))
    with RESULTS.open("a") as f:
        f.write(json.dumps(row) + "\n")
    DONE_RUNS.mkdir(parents=True, exist_ok=True)
    shutil.move(str(base), str(DONE_RUNS / name))
    return row


def best(r: dict) -> float:
    """The run's cost from the source that sees all of it: OpenCode's own
    figure for OpenCode, the tokens at list prices for Claude and Codex. The
    key's bill ("billed") checks both while nothing else spends on the key."""
    if r["runner"] == "acp":
        return r.get("harness_cost") or 0.0
    return r.get("priced") if r.get("priced") is not None else r["cost"]


def report(_args=None) -> None:
    rows = [json.loads(l) for l in RESULTS.read_text().splitlines()] if RESULTS.exists() else []
    print(f"{'task':<14} {'arm':<12} {'pass':>4} {'cost':>7} {'billed':>7} {'min':>5} {'calls':>5} "
          f"{'max ctx':>8} {'wakes':>5}")
    for r in rows:
        print(f"{r['task']:<14} {r['arm']:<12} {'yes' if r['passed'] else 'no':>4} "
              f"{best(r):>7.3f} {r['cost']:>7.3f} {r['minutes']:>5} {r['tool_calls']:>5} "
              f"{r['max_context'] or 0:>8} {r['wakes']:>5}")
    arms: dict[str, list] = {}
    for r in rows:
        arms.setdefault(r["arm"], []).append(r)
    print(f"\n{'arm':<12} {'runs':>4} {'passed':>6} {'cost':>7} {'$/pass':>7}")
    for a, rs in sorted(arms.items()):
        cost, passed = sum(best(r) for r in rs), sum(r["passed"] for r in rs)
        print(f"{a:<12} {len(rs):>4} {passed:>6} {cost:>7.3f} "
              f"{(cost / passed) if passed else float('nan'):>7.3f}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--task", action="append", required=True)
    r.add_argument("--arm", action="append", required=True)
    sub.add_parser("report")
    a = ap.parse_args(argv)
    if a.cmd == "report":
        return report()
    tasks = {t["id"]: t for t in json.loads((HERE / "tasks.json").read_text())}
    for tid in a.task:
        for arm in a.arm:
            row = run_one(tasks[tid], arm)
            print(f"{tid} {arm}: {'PASS' if row['passed'] else 'fail'} ${row['cost']:.3f} "
                  f"{row['minutes']} min, {row['tool_calls']} calls, ctx {row['max_context']}, "
                  f"hidden {row['hidden']!r}, suite {row['suite']!r}", flush=True)


if __name__ == "__main__":
    main()
