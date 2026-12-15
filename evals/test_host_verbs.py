"""HostRunner's optional verbs (downstream ask #15).

A downstream team asked for a language-server runner: their host runs its
agents in a local language server, and their adapter (~440 lines) did what
every custom host needs -- list models, title and archive conversations,
mark one read when nothing in it was for the operator, judge with the host's
model. Instead of a runner that knows one host's method names, HostRunner
takes each as an optional command (JSON on stdin), and the host keeps a
short shim. Acceptance, reworded: the stock supervisor runs a two-agent team
on such a host with only the shim and config.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from ateam import recall  # noqa: E402
from ateam import runner as runner_lib  # noqa: E402
from ateam.runner_host import HostRunner  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402
from ateam.transport_file import FileTransport  # noqa: E402

HOST = str(ROOT / "evals" / "fixture_host.py")


def verb(name):
    return [sys.executable, HOST, name]


@pytest.fixture
def host(tmp_path, monkeypatch):
    td = tmp_path / "teams" / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    signals = tmp_path / "signals"
    signals.mkdir()
    log = tmp_path / "host.jsonl"
    config = {
        "start": [sys.executable, HOST, "start", "--agent", "{agent}",
                  "--model", "{model}", "--prompt", "{prompt}"],
        "deliver": [sys.executable, HOST, "send", "--conversation", "{conversation}",
                    "--message", "{message}"],
        "cancel": [sys.executable, HOST, "cancel", "{conversation}"],
        "signal_dir": str(signals), "timeout": 3, "poll_seconds": 0.05,
        "verbs": {"list_models": verb("models"), "title": verb("title"),
                  "archive": verb("archive"), "mark_read": verb("mark-read"),
                  "judge": verb("judge")},
    }
    (td / "roster.json").write_text(json.dumps({
        "supervisor": {"runner": "ateam.runner_host:HostRunner", "runner_config": config},
        "agents": [{"name": "tpm", "role": "coordinates", "is_principal": True},
                   {"name": "coder", "role": "implements"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    monkeypatch.setenv("FAKE_HOST_LOG", str(log))
    monkeypatch.setenv("FAKE_HOST_SIGNALS", str(signals))
    monkeypatch.setenv("FAKE_HOST_DELAY", "0.1")
    for k in ("FAKE_HOST_HANG", "FAKE_HOST_FAIL", "FAKE_HOST_MODELS", "FAKE_HOST_JUDGE"):
        monkeypatch.delenv(k, raising=False)
    return td, log, config


def calls(log, kind=None):
    rows = [json.loads(l) for l in log.read_text().splitlines() if l.strip()]
    return [r for r in rows if kind is None or r["call"] == kind]


def test_the_host_lists_its_models(host, monkeypatch):
    td, log, config = host
    monkeypatch.setenv("ATEAM_MODEL_CHECK", "1")              # the suite turns listing off
    monkeypatch.setenv("FAKE_HOST_MODELS", '["lsp-fast", "lsp-strong"]')
    assert [m["id"] for m in HostRunner.list_models(config)] == ["lsp-fast", "lsp-strong"]
    assert runner_lib.model_available("lsp-strong", team_dir=td) is True
    assert runner_lib.model_available("gone-model", team_dir=td) is False
    monkeypatch.setenv("FAKE_HOST_MODELS", "not json")
    assert HostRunner.list_models({**config, "models": ["fallback"]})[0]["id"] == "fallback"


def test_a_new_conversation_is_titled_and_a_retired_one_archived(host):
    td, log, config = host
    r = HostRunner(config)
    assert r.wake("coder", "hello") == ""
    (title,) = calls(log, "title")
    assert title["payload"] == {"conversation": "conv-1", "agent": "coder", "title": "coder (demo)"}
    r.reset("coder")
    (archive,) = calls(log, "archive")
    assert archive["payload"] == {"conversation": "conv-1", "agent": "coder"}


def test_a_turn_with_nothing_for_the_operator_is_marked_read(host):
    td, log, config = host
    r = HostRunner(config)
    r.wake("coder", "warm up")
    assert len(calls(log, "mark-read")) == 1
    load_transport("coder").send_kind("user", "Done: the branch is ready.", kind="work")
    r.wake("coder", "another")                       # this turn told the operator
    assert len(calls(log, "mark-read")) == 1


def test_recall_can_judge_with_the_hosts_own_model(host, monkeypatch):
    td, log, config = host
    monkeypatch.setenv("FAKE_HOST_JUDGE", 'Sure:\n```json\n{"apply": ["m1"]}\n```')
    b = recall.backend_for({**recall.DEFAULTS, "judge_via": "runner", "judge": "lsp-strong"})
    assert b.available and not b.can_embed
    assert b.ask("which apply?") == {"apply": ["m1"]}
    (j,) = calls(log, "judge")
    assert j["model"] == "lsp-strong" and j["prompt"] == "which apply?"


def test_a_failing_verb_does_not_fail_the_turn(host):
    td, log, config = host
    config["verbs"]["title"] = [sys.executable, "-c", "import sys; sys.exit(3)"]
    assert HostRunner(config).wake("coder", "hello") == ""
    errors = [json.loads(l) for l in (td / "events.jsonl").read_text().splitlines()
              if '"host_verb"' in l]
    assert errors and errors[0]["verb"] == "title" and "exited 3" in errors[0]["error"]


def test_the_stock_supervisor_runs_a_two_agent_team_on_the_host(host):
    td, log, config = host
    load_transport("user").send("tpm", "Ask coder to say hi.")
    sup = Supervisor(["tpm", "coder"], HostRunner(config), quiet=True)
    try:
        for _ in range(8):
            if not sup.step():
                break
    finally:
        sup.close()
    started = {c["agent"] for c in calls(log, "start")}
    assert "tpm" in started
    assert calls(log, "title")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
