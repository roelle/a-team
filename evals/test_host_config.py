"""The supervisor from one host file (downstream ask #22).

Acceptance: the supervisor starts from the file alone, with no wrapper
setting the environment.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import host_config, runner as runner_lib  # noqa: E402

HOST = str(ROOT / "evals" / "fixture_host.py")


@pytest.fixture
def host(tmp_path):
    td = tmp_path / "team"
    (td / "inbox").mkdir(parents=True)
    (td / "roster.json").write_text(json.dumps({
        "supervisor": {"runner": "ateam.runner_sdk:SdkRunner", "manager": "nobody"},
        "agents": [{"name": "lead", "role": "leads"}, {"name": "coder", "role": "builds"}]}))
    signals = tmp_path / "signals"
    signals.mkdir()
    log = tmp_path / "host.jsonl"
    cfg = tmp_path / "a-team-host.json"
    cfg.write_text(json.dumps({
        "runner": "ateam.runner_host:HostRunner",
        "runner_config": {"start": [sys.executable, HOST, "start", "--agent", "{agent}",
                                    "--model", "{model}", "--prompt", "{prompt}"],
                          "deliver": [sys.executable, HOST, "send", "--conversation",
                                      "{conversation}", "--message", "{message}"],
                          "signal_dir": str(signals), "timeout": 20, "poll_seconds": 0.05},
        "manager": "lead", "max_hops": 5,
        "paths": {"team_dir": str(td), "durable_dir": str(tmp_path / "durable")},
        "env": {"FAKE_HOST_LOG": str(log), "FAKE_HOST_SIGNALS": str(signals),
                "FAKE_HOST_DELAY": "0.1", "ATEAM_MODEL_CHECK": "0"}}))
    return td, log, cfg


def test_the_supervisor_starts_from_the_file_alone(host):
    td, log, cfg = host
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ATEAM_", "FAKE_HOST_"))}
    env.update(PYTHONPATH=str(ROOT), ATEAM_HOST_CONFIG=str(cfg))
    r = subprocess.run([sys.executable, "-m", "ateam.supervisor", "--say", "lead: hello",
                        "--no-require-review"], capture_output=True, text=True, env=env, cwd=ROOT,
                       timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    started = [json.loads(l) for l in log.read_text().splitlines() if '"start"' in l]
    assert started and started[0]["agent"] == "lead"            # the file's runner ran it
    assert json.loads((td / "conversations.json").read_text())["lead"]   # in the file's team


def test_the_file_wins_over_the_roster_and_explicit_env_over_the_file(host, monkeypatch):
    td, _, cfg = host
    monkeypatch.setenv("ATEAM_HOST_CONFIG", str(cfg))
    spec, config, _ = runner_lib.team_runner(td)
    assert spec == "ateam.runner_host:HostRunner" and config["timeout"] == 20
    monkeypatch.setenv("ATEAM_DURABLE_DIR", "/explicit")
    host_config.apply_env()
    assert os.environ["ATEAM_DURABLE_DIR"] == "/explicit"
    cfg.write_text("{not json")
    with pytest.raises(host_config.HostConfigError):
        host_config.load()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
