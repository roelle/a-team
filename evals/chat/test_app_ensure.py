"""`a-team ensure`: one server, one token, however many times it is asked.

Downstream (ask #20) started the app from scripts; each start minted a new
token, so a second start meant two servers and a stale link, and their
adapter carried ~290 lines to manage it.
"""
import os
import re
import signal
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def setup(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ATEAM_")}
    env.update(PYTHONPATH=str(ROOT), ATEAM_PEOPLE=str(tmp_path / "cfg" / "people.json"))
    (tmp_path / "teams").mkdir()
    port = free_port()
    pids = []
    yield tmp_path, env, port, pids
    pid_file = tmp_path / "cfg" / "app.pid"
    if pid_file.exists():
        pids.append(int(pid_file.read_text()))
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:
            pass


def ensure(tmp_path, env, port, *extra):
    return subprocess.run([sys.executable, "-m", "ateam.chat", "ensure", "--port", str(port),
                           "--teams-root", str(tmp_path / "teams"), "--wait", "30", *extra],
                          capture_output=True, text=True, env=env, timeout=60)


def test_two_calls_start_one_server_with_one_token(setup):
    tmp_path, env, port, pids = setup
    first = ensure(tmp_path, env, port)
    assert first.returncode == 0, first.stderr
    pids.append(int(re.search(r"pid (\d+)", first.stdout).group(1)))
    token_file = tmp_path / "cfg" / "token"
    token = token_file.read_text().strip()
    assert token and token not in first.stdout
    url_file = tmp_path / "cfg" / "url"
    assert url_file.read_text().strip() == f"http://127.0.0.1:{port}/?token={token}"
    for f in (token_file, url_file):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    second = ensure(tmp_path, env, port)
    assert second.returncode == 0 and "already running" in second.stdout
    assert token_file.read_text().strip() == token


def test_a_rotated_token_does_not_take_over_a_running_server(setup):
    tmp_path, env, port, pids = setup
    first = ensure(tmp_path, env, port)
    pids.append(int(re.search(r"pid (\d+)", first.stdout).group(1)))
    rotated = ensure(tmp_path, env, port, "--rotate-token")
    assert rotated.returncode != 0 and "answered 401" in rotated.stderr


def test_the_public_url_command_gives_the_base(setup):
    tmp_path, env, port, pids = setup
    out = ensure(tmp_path, env, port, "--public-url-command", "echo https://box.tail1234.ts.net")
    pids.append(int(re.search(r"pid (\d+)", out.stdout).group(1)))
    token = (tmp_path / "cfg" / "token").read_text().strip()
    assert (tmp_path / "cfg" / "url").read_text().strip() == f"https://box.tail1234.ts.net/?token={token}"
