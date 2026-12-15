"""Tests for the runner-generic CLI: `python -m ateam.runner ...`.

Ask 23. reset --no-distill retires an agent's conversation directly (for a
context too large to distill), refused while a turn is in flight unless
--force; sessions lists conversation ids; render and env show what the runner
would start an agent with. Runs offline on a scratch team, no model calls.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ateam import runner as runner_lib


HOST_CONFIG = {"start": ["echo", "{agent}"], "deliver": ["echo"],
               "signal_dir": "sig"}


def _run(team_dir: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    e = {**os.environ, "ATEAM_TEAM_DIR": str(team_dir)}
    if env:
        e.update(env)
    return subprocess.run(
        [sys.executable, "-m", "ateam.runner", "--team-dir", str(team_dir), *args],
        capture_output=True, text=True, env=e, cwd=str(ROOT))


def _team(tmp_path: Path, conversations: dict | None = None,
          inflight: dict | None = None) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "roster.json").write_text(json.dumps({
        "agents": [{"name": "alice", "role": "dev"},
                   {"name": "bob", "role": "qa"}]}))
    if conversations is not None:
        (tmp_path / "conversations.json").write_text(json.dumps(conversations))
    if inflight is not None:
        (tmp_path / "inflight.json").write_text(json.dumps(inflight))
    return tmp_path


def test_reset_no_distill_retires_conversation(tmp_path):
    """reset --no-distill drops the live id and writes the retired row."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa",
                                                   "bob": "conv-bbb"})
    r = _run(team, "reset", "--no-distill", "alice")
    assert r.returncode == 0, r.stderr
    assert json.loads((team / "conversations.json").read_text()) == {"bob": "conv-bbb"}
    retired = [json.loads(l) for l in
               (team / "conversations_retired.jsonl").read_text().splitlines() if l.strip()]
    assert any(rec["agent"] == "alice" and rec["conversation"] == "conv-aaa"
               for rec in retired), retired


def test_reset_refuses_while_turn_in_flight(tmp_path):
    """A turn in flight blocks reset unless --force."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"},
                 inflight={"alice": {"ts": "2026-12-15 05:00:00", "handle": {}}})
    r = _run(team, "reset", "--no-distill", "alice")
    assert r.returncode != 0
    assert "in flight" in r.stderr
    # Conversation untouched.
    assert json.loads((team / "conversations.json").read_text()) == {"alice": "conv-aaa"}


def test_reset_force_retires_despite_inflight(tmp_path):
    """--force retires the conversation even with a turn in flight."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"},
                 inflight={"alice": {"ts": "2026-12-15 05:00:00", "handle": {}}})
    r = _run(team, "reset", "--no-distill", "--force", "alice")
    assert r.returncode == 0, r.stderr
    assert json.loads((team / "conversations.json").read_text()) == {}
    retired = (team / "conversations_retired.jsonl").read_text()
    assert "conv-aaa" in retired


def test_reset_without_no_distill_is_refused(tmp_path):
    """A bare reset would need a distill turn; it points at `cycle` instead."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "reset", "alice")
    assert r.returncode != 0
    assert "--no-distill" in r.stderr
    assert json.loads((team / "conversations.json").read_text()) == {"alice": "conv-aaa"}


def test_reset_unknown_agent(tmp_path):
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "reset", "--no-distill", "nobody")
    assert r.returncode != 0
    assert "unknown agent" in r.stderr


def test_sessions_lists_conversation_ids(tmp_path):
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "sessions")
    assert r.returncode == 0, r.stderr
    lines = dict(l.split("\t") for l in r.stdout.splitlines() if l.strip())
    assert lines["alice"] == "conv-aaa"
    assert lines["bob"] == "(none)"


def test_render_shows_the_start_command(tmp_path):
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "render", "alice",
             env={"ATEAM_RUNNER": "ateam.runner_host:HostRunner",
                  "ATEAM_RUNNER_CONFIG": json.dumps(HOST_CONFIG)})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["command"] == ["echo", "alice"]


def test_env_shows_ateam_agent_and_team(tmp_path):
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "env", "alice",
             env={"ATEAM_RUNNER": "ateam.runner_host:HostRunner",
                  "ATEAM_RUNNER_CONFIG": json.dumps(HOST_CONFIG)})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["ATEAM_AGENT"] == "alice"
    assert doc["ATEAM_TEAM_DIR"] == str(team)


def test_env_does_not_leak_a_secret_in_the_environment(tmp_path):
    """F1: `env` must never print a secret's value.

    The environment this CLI runs in carries the keys that run agents
    (OPENAI_API_KEY, ...) and whatever else the operator exported. `env` is
    for inspecting what a runner would hand a host, not for dumping secrets.
    A name that looks like a secret is shown with its value redacted.
    """
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    secret = "sk-do-not-print-this-9c1f"
    r = _run(team, "env", "alice",
             env={"ATEAM_RUNNER": "ateam.runner_host:HostRunner",
                  "ATEAM_RUNNER_CONFIG": json.dumps(HOST_CONFIG),
                  "OPENAI_API_KEY": secret,
                  "MY_SERVICE_TOKEN": "tok-also-secret",
                  "DB_PASSWORD": "hunter2"})
    assert r.returncode == 0, r.stderr
    assert secret not in r.stdout, "the secret value leaked"
    assert "tok-also-secret" not in r.stdout
    assert "hunter2" not in r.stdout
    doc = json.loads(r.stdout)
    # The names are still shown, so the operator sees they are set.
    for name in ("OPENAI_API_KEY", "MY_SERVICE_TOKEN", "DB_PASSWORD"):
        assert name in doc, f"{name} vanished; the point is to show it is set"
        assert doc[name] != ""


def test_env_still_shows_ordinary_variables(tmp_path):
    """Over-redacting would make `env` useless: a plain variable is shown."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "env", "alice",
             env={"ATEAM_RUNNER": "ateam.runner_host:HostRunner",
                  "ATEAM_RUNNER_CONFIG": json.dumps(HOST_CONFIG),
                  "MY_PLAIN_SETTING": "visible-value"})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["MY_PLAIN_SETTING"] == "visible-value"


def test_redact_env_keeps_the_shape_of_a_secret():
    """The redactor is a pure function the CLI and tests share."""
    env = {"OPENAI_API_KEY": "sk-abc", "PATH": "/usr/bin", "X_AUTH_TOKEN": "t",
           "AWS_SECRET_ACCESS_KEY": "s", "HOME": "/home/x"}
    out = runner_lib.redact_env(env)
    assert out["OPENAI_API_KEY"] != "sk-abc"
    assert out["X_AUTH_TOKEN"] != "t"
    assert out["AWS_SECRET_ACCESS_KEY"] != "s"
    assert out["PATH"] == "/usr/bin"
    assert out["HOME"] == "/home/x"


def test_redact_env_covers_names_qa_found_missing():
    """F2: a secret named without KEY or TOKEN is still a secret.

    GPG_PASSPHRASE, AWS_SESSION, AUTHORIZATION and COOKIE all carry a
    credential with no telltale word; the first list let them through.
    """
    env = {"GPG_PASSPHRASE": "p", "AWS_SESSION": "s", "AUTHORIZATION": "Bearer x",
           "HTTP_COOKIE": "c", "MY_PRIVATE_PEM": "-----BEGIN", "NORMAL": "keep"}
    out = runner_lib.redact_env(env)
    for name in ("GPG_PASSPHRASE", "AWS_SESSION", "AUTHORIZATION",
                 "HTTP_COOKIE", "MY_PRIVATE_PEM"):
        assert out[name] != env[name], f"{name} still leaks"
        assert out[name] == runner_lib.REDACTED
    assert out["NORMAL"] == "keep"


def test_redact_env_redacts_credentials_inside_a_url():
    """A URL value carries a password with no secret word in its name.

    DATABASE_URL, REDIS_URL and the like: no name part catches them, so the
    value's shape (`user:pass@`, user possibly empty) is what is redacted.
    """
    env = {"DATABASE_URL": "postgres://alice:s3cr3t@db.internal:5432/app",
           "REDIS_URL": "redis://:topsecret@cache:6379/0",
           "PLAIN_URL": "https://example.com/path",
           "MAILTO_LIKE": "user@host.com",
           "HOME": "/home/x"}
    out = runner_lib.redact_env(env)
    assert out["DATABASE_URL"] == runner_lib.REDACTED
    assert out["REDIS_URL"] == runner_lib.REDACTED
    # No credentials: still shown, so `env` stays useful.
    assert out["PLAIN_URL"] == "https://example.com/path"
    assert out["MAILTO_LIKE"] == "user@host.com"
    assert out["HOME"] == "/home/x"


def test_env_end_to_end_does_not_leak_a_passphrase(tmp_path):
    """F2, through the real CLI: a passphrase in the env is redacted."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})
    r = _run(team, "env", "alice",
             env={"ATEAM_RUNNER": "ateam.runner_host:HostRunner",
                  "ATEAM_RUNNER_CONFIG": json.dumps(HOST_CONFIG),
                  "GPG_PASSPHRASE": "correct horse battery staple",
                  "AUTHORIZATION": "Bearer live-token-123"})
    assert r.returncode == 0, r.stderr
    assert "correct horse battery staple" not in r.stdout
    assert "live-token-123" not in r.stdout
    doc = json.loads(r.stdout)
    assert doc["GPG_PASSPHRASE"] == runner_lib.REDACTED


def test_render_on_in_process_runner_says_so(tmp_path):
    """A runner with no command line to show reports that, not a blank."""
    team = _team(tmp_path / "team", conversations={"alice": "conv-aaa"})

    class InProcess(runner_lib.Runner):
        label = "inproc"

        def wake(self, agent, message):  # pragma: no cover - not called
            return ""

    assert InProcess({"start": ["echo"]}).launch("alice") is None


if __name__ == "__main__":
    sys.exit(pytest.main(["-v", __file__]))
