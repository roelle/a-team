"""The startup line carries the token only on a first run by hand: under a
service (--no-open, or ATEAM_TOKEN from an EnvironmentFile) stdout goes to a
log others can read. Assertions here never put a token into pytest's output."""
import os
import stat

import pytest

from ateam.chat import server as server_module

FAKE = "fake-test-token-not-a-real-one"


@pytest.fixture
def started(tmp_path, monkeypatch, capsys):
    """Run main() up to serving, then stop; return (app, stdout)."""
    monkeypatch.setenv("ATEAM_PEOPLE", str(tmp_path / "config" / "people.json"))
    monkeypatch.delenv("ATEAM_AGENT", raising=False)
    monkeypatch.delenv("ATEAM_TOKEN", raising=False)
    seen = {}
    real = server_module.serve

    def serve(app, host, port):
        httpd = real(app, host, port)
        seen["app"] = app
        httpd.serve_forever = lambda: httpd.server_close()
        return httpd
    monkeypatch.setattr(server_module, "serve", serve)

    def run(*args):
        assert server_module.main(["--teams-root", str(tmp_path / "teams"),
                                   "--port", "0", *args]) == 0
        return seen["app"], capsys.readouterr().out
    return run


def test_a_token_from_ateam_token_is_not_printed(started, monkeypatch, tmp_path):
    monkeypatch.setenv("ATEAM_TOKEN", FAKE)
    app, out = started("--no-open")
    assert app.token == FAKE
    leaked = FAKE in out
    assert not leaked, "the ATEAM_TOKEN was printed"
    assert "http://127.0.0.1:" in out and "ATEAM_TOKEN" in out
    assert not (tmp_path / "config" / "token").exists()


def test_a_token_from_ateam_token_is_not_printed_even_without_no_open(started, monkeypatch):
    monkeypatch.setenv("ATEAM_TOKEN", FAKE)
    _, out = started()
    leaked = FAKE in out
    assert not leaked, "the ATEAM_TOKEN was printed"


def test_no_open_keeps_a_generated_token_out_of_stdout_and_in_a_private_file(started, tmp_path):
    app, out = started("--no-open")
    leaked = app.token in out
    assert not leaked, "the generated token was printed"
    f = tmp_path / "config" / "token"
    assert str(f) in out
    kept = f.read_text().strip() == app.token
    assert kept, "the token file does not hold the token"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600


def test_a_first_run_by_hand_still_prints_the_link(started, monkeypatch, tmp_path):
    monkeypatch.setattr(server_module, "opens_browser", lambda asked, host: False)
    app, out = started()
    shown = f"/?token={app.token}" in out
    assert shown, "the first-run link lost its token"
    assert not (tmp_path / "config" / "token").exists()
