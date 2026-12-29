"""HostRunner over a host's own local HTTPS service (ateam.host_http).

A real TLS server on loopback, with certificates made by openssl: what is
sent, what is refused, and that nothing is sent twice.
"""
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ateam import host_http, runner as runner_lib  # noqa: E402
from ateam.host_http import ConfigError, LocalHTTPS, Refused, Unconfirmed  # noqa: E402
from ateam.runner_host import HostRunner  # noqa: E402
from ateam.supervisor import Supervisor  # noqa: E402
from ateam.transport import load as load_transport  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
TOKEN = "s3cret-token-value"


def certificate(d: Path, name: str, san: str) -> tuple[Path, Path]:
    crt, key = d / f"{name}.pem", d / f"{name}.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                    "-nodes", "-days", "2", "-subj", f"/CN={name}", "-addext", f"subjectAltName={san}",
                    "-keyout", str(key), "-out", str(crt)], check=True, capture_output=True)
    return crt, key


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    d = tmp_path_factory.mktemp("certs")
    return {"ip": certificate(d, "ip", "IP:127.0.0.1"),
            "name": certificate(d, "name", "DNS:localhost"),
            "other": certificate(d, "other", "IP:127.0.0.1")}


class Service:
    """A fake host's service. `answers` maps an endpoint to (status, body),
    or to a callable given the handler."""

    def __init__(self, cert, signals: Path):
        self.got, self.answers, self.signals = [], {}, signals
        service = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                service.got.append((self.path, body, dict(self.headers)))
                a = service.answers.get(self.path, (200, {}))
                if callable(a):
                    a = a(self)
                    if a is None:
                        return
                status, doc = a
                out = doc.encode() if isinstance(doc, str) else json.dumps(doc).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/Elsewhere")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *a: None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*map(str, cert))
        self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.url = f"https://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def paths(self):
        return [p for p, _, _ in self.got]

    def end_turn(self, conv):
        with (self.signals / f"{conv}.jsonl").open("a") as f:
            f.write(json.dumps({"turn": "ended", "total_tokens": 5}) + "\n")

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def service(certs, tmp_path):
    signals = tmp_path / "signals"
    signals.mkdir()
    s = Service(certs["ip"], signals)

    def start(h):
        s.end_turn("conv-1")
        return 200, {"conversation_id": "conv-1"}

    def deliver(h):
        s.end_turn("conv-1")
        return 200, {}
    s.answers.update({"/Start": start, "/Deliver": deliver})
    yield s
    s.close()


@pytest.fixture
def transport(service, certs, tmp_path):
    token = tmp_path / "token"
    token.write_text(TOKEN + "\n")
    token.chmod(0o600)
    return {"type": "local_https", "protocol": "connect_json", "url": service.url,
            "auth": {"token_file": str(token), "header": "X-Csrf-Token"},
            "tls": {"ca_file": str(certs["ip"][0])},
            "start": {"endpoint": "/Start", "response_path": "conversation_id",
                      "body": {"agent": "{agent}", "model": "{model}", "prompt": "{prompt}"}},
            "deliver": {"endpoint": "/Deliver",
                        "body": {"id": "{conversation}", "text": "{message}", "urgent": True,
                                 "parts": [{"n": 1, "by": "for {agent}"}]}},
            "cancel": {"endpoint": "/Cancel", "body": {"id": "{conversation}"}}}


@pytest.fixture
def team(tmp_path, service, transport, monkeypatch):
    td = tmp_path / "teams" / "demo" / "team"
    (td / "inbox").mkdir(parents=True)
    config = {"transport": transport, "signal_dir": str(service.signals),
              "timeout": 3, "start_timeout": 1, "poll_seconds": 0.02, "model_map": {"*": "m-1"}}
    (td / "roster.json").write_text(json.dumps({
        "supervisor": {"runner": "ateam.runner_host:HostRunner", "runner_config": config},
        "agents": [{"name": "tpm", "role": "coordinates", "is_principal": True},
                   {"name": "coder", "role": "implements"}]}))
    monkeypatch.setenv("ATEAM_TEAM_DIR", str(td))
    return td, config


def client(transport, **changes):
    return LocalHTTPS({**transport, **changes}, timeout=1)


def deliver(c, message="hi"):
    return c.request("deliver", agent="coder", conversation="conv-1", model="m", message=message)


# --- a turn ---------------------------------------------------------------

def test_a_turn_is_two_requests_and_the_stop_hook(team, service):
    td, config = team
    message = 'say "hi" to {agent}\n{"json": true} `x`'
    assert HostRunner(config).wake("coder", message) == ""
    (start, deliver_) = service.got
    assert start[0] == "/Start" and start[1]["agent"] == "coder" and start[1]["model"] == "m-1"
    assert start[1]["prompt"].startswith("This session was created")
    path, body, headers = deliver_
    assert path == "/Deliver" and body["id"] == "conv-1"
    assert body["text"].endswith(message), "a message is data: nothing in it is filled in"
    assert body["urgent"] is True and body["parts"] == [{"n": 1, "by": "for coder"}]
    assert headers["X-Csrf-Token"] == TOKEN and headers["Connect-Protocol-Version"] == "1"
    assert headers["Content-Type"] == "application/json"


def test_a_start_that_stays_a_command_and_the_rest_requests(team, service):
    td, config = team
    del config["transport"]["start"]
    config["start"] = [sys.executable, "-c", (
        "import json,pathlib;pathlib.Path(%r).open('a').write('{}\\n');"
        "print(json.dumps({'conversation_id':'conv-1'}))" % str(service.signals / "conv-1.jsonl"))]
    assert HostRunner(config).wake("coder", "go") == ""
    assert service.paths() == ["/Deliver"]


def test_a_turn_past_its_timeout_is_cancelled_by_request(team, service):
    td, config = team
    r = HostRunner({**config, "timeout": 0.5})
    assert r.wake("coder", "one") == ""
    service.answers["/Deliver"] = (200, {})
    assert "timed out" in r.wake("coder", "two")
    assert service.got[-1][:2] == ("/Cancel", {"id": "conv-1"})


def test_a_team_runs_on_it(team, service):
    td, config = team
    load_transport("user").send("coder", "UNIQUE-JOB")
    sup = Supervisor(["tpm", "coder"], HostRunner(config), quiet=True, poll=0.05, require_review=False)
    try:
        assert sup.run_until_idle() == 1
    finally:
        sup.close()
    assert service.paths() == ["/Start", "/Deliver"]


# --- never twice ----------------------------------------------------------

def test_a_delivery_with_no_answer_is_waited_for_not_repeated(team, service):
    """The host takes the job, then the connection drops. One delivery."""
    td, config = team

    def drop(h):
        service.end_turn("conv-1")
        h.connection.shutdown(socket.SHUT_RDWR)
    service.answers["/Deliver"] = drop
    load_transport("user").send("coder", "UNIQUE-JOB")
    sup = Supervisor(["tpm", "coder"], HostRunner(config), quiet=True, poll=0.05, require_review=False)
    try:
        assert sup.run_until_idle() == 1
    finally:
        sup.close()
    assert service.paths() == ["/Start", "/Deliver"]
    events = (td / "events.jsonl").read_text()
    assert "host_deliver_unconfirmed" in events and '"failure"' not in events


@pytest.mark.parametrize("answer", [
    lambda h: time.sleep(1.5),                                          # no answer in time
    lambda h: h.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n{"),    # cut off
    (504, {}), (408, {}), (400, {"code": "canceled"}), (500, {"code": "deadline_exceeded"})])
def test_what_leaves_a_delivery_in_doubt(service, transport, answer):
    service.answers["/Deliver"] = answer
    with pytest.raises(Unconfirmed):
        deliver(client(transport))
    assert service.paths() == ["/Deliver"]


def test_a_slow_trickle_of_an_answer_still_ends_at_the_timeout(service, transport):
    def trickle(h):
        h.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n")
        for _ in range(30):
            h.wfile.write(b" ")
            h.wfile.flush()
            time.sleep(0.1)
    service.answers["/Deliver"] = trickle
    t0 = time.monotonic()
    with pytest.raises(Unconfirmed):
        deliver(client(transport))
    assert time.monotonic() - t0 < 2


@pytest.mark.parametrize("status,doc", [
    (404, {"code": "not_found", "message": "no such conversation"}),
    (500, {"code": "unknown", "message": "no such conversation"}), (302, {}), (429, "slow down")])
def test_an_error_answer_is_a_failed_delivery_at_once(service, transport, status, doc):
    service.answers["/Deliver"] = (status, doc)
    with pytest.raises(Refused) as e:
        deliver(client(transport))
    assert f"HTTP {status}" in str(e.value)
    if isinstance(doc, dict) and doc:
        assert "no such conversation" in str(e.value)
    assert service.paths() == ["/Deliver"], "no redirect is followed and nothing is repeated"


def test_a_start_without_an_id_is_refused(team, service):
    td, config = team
    for doc in ({}, {"conversation_id": ""}, {"conversation_id": {"id": 1}}, "not json"):
        service.answers["/Start"] = (200, doc)
        reply = HostRunner(config).wake("coder", "go")
        assert reply.startswith("[error:")
    assert set(service.paths()) == {"/Start"}
    assert HostRunner(config).conversation_id("coder") is None


# --- where it goes ---------------------------------------------------------

def test_a_restarted_host_is_found_on_its_new_port(service, transport, certs, tmp_path):
    where, count = tmp_path / "url", tmp_path / "count"
    where.write_text(service.url)
    find = [sys.executable, "-c",
            f"import pathlib;pathlib.Path({str(count)!r}).open('a').write('x');"
            f"print(pathlib.Path({str(where)!r}).read_text())"]
    t = {k: v for k, v in transport.items() if k != "url"}
    c = client(t, discover_argv=find)
    deliver(c)
    deliver(c)
    assert count.read_text() == "x", "asked once, not for every request"
    service.close()
    again = Service(certs["ip"], service.signals)
    try:
        where.write_text(again.url)
        deliver(c)
        assert again.paths() == ["/Deliver"] and count.read_text() == "xx"
    finally:
        again.close()
    with pytest.raises(Refused) as e:           # gone for good: tried twice, then said
        deliver(c)
    assert runner_lib.is_retryable(str(e.value)) and not runner_lib.is_capacity(str(e.value)), \
        "a host that is down is waited out, on the same model"


@pytest.mark.parametrize("printed", ["", "https://127.0.0.1:1 extra", "https://example.com:1",
                                     "http://127.0.0.1:1"])
def test_discovery_gives_one_local_https_url_or_nothing(transport, printed):
    t = {k: v for k, v in transport.items() if k != "url"}
    with pytest.raises(Refused):
        deliver(client(t, discover_argv=[sys.executable, "-c", f"print({printed!r})"]))


@pytest.mark.parametrize("url", ["http://127.0.0.1:1", "https://10.0.0.1:1", "https://example.com",
                                 "https://127.0.0.1.example.com", "https://u:p@127.0.0.1:1",
                                 "https://127.0.0.1:1/base", "https://127.0.0.1:1?x=1", "nonsense",
                                 "https://127.0.0.1:99999"])
def test_only_this_machine_over_https(transport, url):
    with pytest.raises(ConfigError):
        client(transport, url=url)


def test_a_name_that_resolves_elsewhere_is_refused(transport, monkeypatch):
    class Elsewhere:
        def getpeername(self):
            return ("93.184.216.34", 443)

        def close(self):
            pass
    monkeypatch.setattr(host_http.socket, "create_connection", lambda *a, **k: Elsewhere())
    with pytest.raises(Refused, match="not on this machine"):
        deliver(client(transport, url="https://localhost:1"))


# --- who it is talking to, and the token -------------------------------------

def test_the_certificate_and_its_name_are_verified(service, transport, certs):
    for tls in ({}, {"ca_file": str(certs["other"][0])},
                {"ca_file": str(certs["ip"][0]), "server_name": "localhost"}):
        with pytest.raises(Refused, match="certificate"):
            deliver(client(transport, tls=tls))
    assert service.got == [], "nothing, the token least of all, was sent"


def test_a_certificate_for_another_name_is_verified_as_that_name(certs, transport, tmp_path):
    s = Service(certs["name"], tmp_path)
    try:
        ca = str(certs["name"][0])
        with pytest.raises(Refused, match="certificate"):
            deliver(client(transport, url=s.url, tls={"ca_file": ca}))
        deliver(client(transport, url=s.url, tls={"ca_file": ca, "server_name": "localhost"}))
        assert s.paths() == ["/Deliver"]
    finally:
        s.close()


def test_the_token_file_must_be_private(service, transport):
    path = Path(transport["auth"]["token_file"])
    c = client(transport)
    path.chmod(0o640)
    with pytest.raises(Refused, match="chmod 600"):
        deliver(c)
    path.chmod(0o600)
    for bad in ("", "a\nX-Other: b"):
        path.write_text(bad)
        with pytest.raises(Refused):
            deliver(c)
    assert service.got == []
    path.write_text("changed")                  # read again for every request
    deliver(client(transport, auth={**transport["auth"], "header": "Authorization", "prefix": "Bearer "}))
    assert service.got[0][2]["Authorization"] == "Bearer changed"


def test_the_token_is_never_on_the_record(team, service, capfd):
    td, config = team
    service.answers["/Deliver"] = (403, {"message": f"bad token {TOKEN}"})
    reply = HostRunner(config).wake("coder", "go")
    assert "bad token [token]" in reply
    out = capfd.readouterr()
    files = "".join(p.read_text() for p in td.rglob("*") if p.is_file())
    assert TOKEN not in reply + out.out + out.err + files


# --- verbs, listing, configuration -----------------------------------------------

def test_the_verbs_can_be_requests(team, service, monkeypatch):
    td, config = team
    monkeypatch.setenv("ATEAM_MODEL_CHECK", "1")
    config["transport"].update({
        "title": {"endpoint": "/Title", "body": {"id": "{conversation}", "title": "{title}"}},
        "archive": {"endpoint": "/Archive", "body": {"id": "{conversation}"}},
        "mark_read": {"endpoint": "/Read", "body": {"id": "{conversation}"}},
        "judge": {"endpoint": "/Judge", "body": {"q": "{prompt}"}, "response_path": "out.0.text"},
        "quota": {"endpoint": "/Quota", "response_path": "usage"},
        "list_models": {"endpoint": "/Models", "response_path": "response.models",
                        "fields": {"id": "modelId", "label": "info.name"}}})
    service.answers.update({
        "/Judge": (200, {"out": [{"text": "yes"}]}),
        "/Quota": (200, {"usage": {"limits": [{"model": "a", "remaining": 0.5}]}}),
        "/Models": (200, {"response": {"models": [
            {"modelId": "a", "info": {"name": "Model A"}}, {"info": {}}, "b"]}})})
    r = HostRunner(config)
    assert r.wake("coder", "go") == ""
    assert service.paths() == ["/Start", "/Title", "/Deliver", "/Read"]
    assert service.got[1][1] == {"id": "conv-1", "title": "coder (demo)"}
    r.reset("coder")
    assert service.got[-1][:2] == ("/Archive", {"id": "conv-1"})
    assert r.judge("apply?") == "yes"
    assert r.read_quota() == {"limits": [{"model": "a", "remaining": 0.5}]}
    assert [(m["id"], m["label"]) for m in HostRunner.list_models(config)] == [("a", "Model A"), ("b", "b")]
    service.answers["/Title"] = (500, {})
    assert r.wake("coder", "again") == "", "a failing verb does not fail the turn"
    assert '"host_verb"' in (td / "events.jsonl").read_text()


@pytest.mark.parametrize("change,said", [
    ({"type": "http"}, "local_https"), ({"protocol": "grpc_web"}, "protocol"),
    ({"discover_argv": ["x"]}, "not both"), ({"verify": False}, "unknown verify"),
    ({"tls": {"insecure": True}}, "unknown insecure"), ({"auth": {"token": "x"}}, "unknown token"),
    ({"auth": {"header": "X-A"}}, "both"), ({"auth": {"token_file": "x", "header": "A: b"}}, "header"),
    ({"deliver": {"endpoint": "https://evil/"}}, "endpoint"), ({"deliver": {"endpoint": "//evil"}}, "endpoint"),
    ({"deliver": {"endpoint": "/a/../b"}}, "endpoint"), ({"cancel": {"endpoint": "/C", "body": {"m": "{message}"}}}, "message"),
    ({"start": {"endpoint": "/S"}}, "response_path")])
def test_a_wrong_configuration_says_so_at_start(team, transport, change, said):
    td, config = team
    with pytest.raises(SystemExit) as e:
        HostRunner({**config, "transport": {**transport, **change}})
    assert said in str(e.value)


def test_an_operation_is_a_command_or_a_request_not_both(team):
    td, config = team
    with pytest.raises(SystemExit, match="deliver is both"):
        HostRunner({**config, "deliver": ["host", "send"]})


def test_render_shows_the_requests(team):
    td, config = team
    shown = HostRunner(config).launch("coder")
    assert shown["command"]["endpoint"] == "/Start" and shown["command"]["body"]["agent"] == "coder"
    assert shown["deliver"]["body"]["id"] == "{conversation}"
    assert TOKEN not in json.dumps({k: shown[k] for k in ("command", "deliver")})


def test_the_check_reads_and_starts_nothing(team, service, capsys):
    td, config = team
    doc = json.loads((td / "roster.json").read_text())
    t = doc["supervisor"]["runner_config"]["transport"]
    t["list_models"] = {"endpoint": "/Models", "response_path": "models"}
    (td / "roster.json").write_text(json.dumps(doc))
    service.answers["/Models"] = (200, {"models": ["a", "b"]})
    assert host_http.main(["--team-dir", str(td)]) == 0
    assert "certificate verified" in capsys.readouterr().out and service.paths() == ["/Models"]
    os.chmod(t["auth"]["token_file"], 0o644)
    assert host_http.main(["--team-dir", str(td)]) == 1
    assert "chmod 600" in capsys.readouterr().out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
