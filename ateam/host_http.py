"""HostRunner's operations as requests to a host's own local HTTPS service.

A host that keeps a service running on this machine (an IDE's, say) can be
asked directly, instead of through a command launched for each operation. In
HostRunner's configuration:

    "transport": {
      "type": "local_https",
      "protocol": "connect_json",              # or "json", the default
      "discover_argv": ["host", "local-url"],  # or "url": "https://127.0.0.1:8443"
      "auth": {"token_file": "~/.host/token", "header": "X-Csrf-Token"},
      "tls": {"ca_file": "~/.host/cert.pem", "server_name": "localhost"},
      "start":   {"endpoint": "/Start", "response_path": "conversation_id",
                  "body": {"agent": "{agent}", "model": "{model}", "prompt": "{prompt}"}},
      "deliver": {"endpoint": "/Deliver", "body": {"id": "{conversation}", "text": "{message}"}},
      "cancel":  {"endpoint": "/Cancel", "body": {"id": "{conversation}"}},
      "list_models": {"endpoint": "/Models", "response_path": "response.models",
                      "fields": {"id": "modelId", "label": "displayName"}}
    }

Each operation is a request here or a command as before, one by one: a start
that takes several requests stays a command while deliver is a request. The
operations are start, deliver, cancel, and the verbs list_models, title,
archive, mark_read, judge and quota. The stop hook is unchanged.

Every request is a POST of `body` as JSON. A placeholder is replaced inside
the JSON's strings, once, so a message with quotes or braces in it arrives
as it is; numbers, booleans and nesting are sent as written. `{team_dir}` is
there for every operation. `response_path` is a dotted path into the answer.
"connect_json" is Connect's unary JSON: the same, with its version header.
gRPC-Web framing is another protocol and is not spoken.

What it holds to:

- The address is https on this machine, and nothing else: a name must
  resolve to loopback. No proxy is used and no redirect is followed.
- The certificate is always verified: against `ca_file` (a self-signed
  certificate can be its own), else the system's. `server_name` is the name
  to verify when the certificate names something other than the address.
- The token is read from its file for each request, so a host may change
  it. The file must be yours and closed to everyone else. The token is
  never logged, and is struck out of anything the host says back. "prefix"
  goes before it in the header ("Bearer ").
- Nothing that may have reached the host is sent again. A request that got
  no answer is `Unconfirmed`, and HostRunner waits for the stop hook (see
  "A delivery that was never confirmed" there). A connection that was never
  made sent nothing: with `discover_argv` the address is asked for again,
  since a restarted host is on a new port, and the request is tried once
  more.

To check a configuration against the running host (it lists the models, if
that is configured, and starts nothing):

    python -m ateam.host_http --team-dir DIR
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

#: The placeholders each operation has a value for.
OPERATIONS = {
    "start": {"agent", "model", "prompt"},
    "deliver": {"agent", "model", "conversation", "message"},
    "cancel": {"agent", "conversation"},
    "list_models": set(),
    "title": {"agent", "conversation", "title"},
    "archive": {"agent", "conversation"},
    "mark_read": {"agent", "conversation"},
    "judge": {"prompt", "model"},
    "quota": set(),
}
SETTINGS = {"type", "protocol", "url", "discover_argv", "auth", "tls"}
PROTOCOLS = {"json": {}, "connect_json": {"Connect-Protocol-Version": "1"}}
MAX_ANSWER = 16 * 1024 * 1024
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_HEADER = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
#: Answers that say the host, or something before it, stopped waiting. The
#: work may have been taken on; every other error answer says it was not.
_UNSURE_STATUS = {408, 499, 502, 504}
_UNSURE_CODE = {"canceled", "deadline_exceeded"}


class ConfigError(ValueError):
    pass


class Refused(RuntimeError):
    """The host did not do it: it said so, or was never reached."""


#: Said when the host is not there. "temporarily" is what the supervisor
#: waits out (runner.RETRYABLE): an IDE being restarted is no reason to retire
#: every conversation in it, as two failures with no passing cause would.
DOWN = "; it may be temporarily down"


class Unconfirmed(RuntimeError):
    """The request may have reached the host, and no answer came."""


def _only(doc, allowed: set, where: str) -> dict:
    if not isinstance(doc, dict):
        raise ConfigError(f"{where} must be an object")
    unknown = sorted(set(doc) - allowed)
    if unknown:
        raise ConfigError(f"{where} has unknown {', '.join(unknown)}; it takes "
                          f"{', '.join(sorted(allowed))}")
    return doc


def _placeholders(value) -> set:
    if isinstance(value, str):
        return set(_PLACEHOLDER.findall(value))
    if isinstance(value, dict):
        return set().union(*map(_placeholders, value.values()))
    if isinstance(value, list):
        return set().union(*map(_placeholders, value))
    return set()


def fill(value, values: dict):
    """`value` with its placeholders replaced, in one pass: what a
    replacement contains is never looked at again."""
    if isinstance(value, str):
        return _PLACEHOLDER.sub(lambda m: str(values.get(m[1], m[0])), value)
    if isinstance(value, dict):
        return {k: fill(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, values) for v in value]
    return value


def dig(doc, path: str):
    """What is at the dotted `path` in `doc`, or None. "" is all of it."""
    for key in path.split(".") if path else []:
        if isinstance(doc, dict):
            doc = doc.get(key)
        elif isinstance(doc, list) and key.isdigit() and int(key) < len(doc):
            doc = doc[int(key)]
        else:
            return None
    return doc


def origin(url: str) -> tuple[str, int]:
    """The host and port of a loopback https origin. Never says the address
    in an error: a port such as 50312 reads as a 503 to whoever sorts them."""
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port or 443
    except ValueError:
        raise ConfigError("the host's address is not a URL") from None
    if u.scheme != "https" or not host:
        raise ConfigError("the host's address must be an https:// URL")
    if u.username is not None or u.password is not None or u.path not in ("", "/") \
            or u.query or u.fragment:
        raise ConfigError("the host's address must be only https://HOST:PORT")
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost" or host.endswith(".localhost")
    if not local:
        raise ConfigError("the host's address must be on this machine: 127.0.0.1, ::1 or localhost")
    return host, port


class LocalHTTPS:
    def __init__(self, config: dict, *, timeout: float = 120):
        c = _only(config, SETTINGS | set(OPERATIONS), "transport")
        if c.get("type") != "local_https":
            raise ConfigError('transport type must be "local_https"')
        self.protocol = c.get("protocol", "json")
        if self.protocol not in PROTOCOLS:
            raise ConfigError(f"transport protocol must be one of {', '.join(PROTOCOLS)}")
        self.timeout = timeout
        self.discover_argv = c.get("discover_argv")
        if bool(c.get("url")) == bool(self.discover_argv):
            raise ConfigError('transport needs "url" or "discover_argv", and not both')
        if self.discover_argv and not (isinstance(self.discover_argv, list) and
                                       all(isinstance(a, str) for a in self.discover_argv)):
            raise ConfigError("discover_argv must be a list of strings")
        self._origin = origin(str(c["url"])) if c.get("url") else None
        auth = _only(c.get("auth") or {}, {"token_file", "header", "prefix"}, "transport auth")
        self.token_file = auth.get("token_file")
        self.header = auth.get("header")
        self.prefix = auth.get("prefix", "")
        if bool(self.token_file) != bool(self.header):
            raise ConfigError('transport auth needs both "token_file" and "header"')
        if self.header and not _HEADER.fullmatch(self.header):
            raise ConfigError("transport auth header is not a header name")
        if not isinstance(self.prefix, str) or not (self.prefix.isprintable() and self.prefix.isascii()):
            raise ConfigError("transport auth prefix is not plain text")
        tls = _only(c.get("tls") or {}, {"ca_file", "server_name"}, "transport tls")
        self.ca_file, self.server_name = tls.get("ca_file"), tls.get("server_name")
        self.operations = {k: self._operation(k, c[k]) for k in OPERATIONS if k in c}

    @staticmethod
    def _operation(name: str, op) -> dict:
        op = _only(op, {"endpoint", "body", "response_path"} |
                   ({"fields"} if name == "list_models" else set()), f"transport {name}")
        path = op.get("endpoint")
        if not isinstance(path, str) or not re.fullmatch(r"/(?!/)[A-Za-z0-9._~/-]*", path) \
                or ".." in path.split("/"):
            raise ConfigError(f"transport {name} endpoint must be a path such as /{name}")
        body = op.get("body", {})
        unknown = _placeholders(body) - OPERATIONS[name] - {"team_dir"}
        if unknown:
            raise ConfigError(f"transport {name} has no value for {{{'}, {'.join(sorted(unknown))}}}")
        if name == "start" and not op.get("response_path"):
            raise ConfigError("transport start needs a response_path, to the conversation's id")
        fields = _only(op.get("fields") or {}, {"id", "label"}, "transport list_models fields")
        return {"endpoint": path, "body": body, "fields": fields,
                "response_path": str(op.get("response_path") or "")}

    def __contains__(self, name: str) -> bool:
        return name in self.operations

    # --- one request -------------------------------------------------------

    def _discover(self) -> tuple[str, int]:
        try:
            r = subprocess.run(self.discover_argv, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=self.timeout)
        except (OSError, subprocess.SubprocessError) as e:
            raise Refused(f"discover_argv did not run: {type(e).__name__}{DOWN}") from None
        lines = (r.stdout or "").split()
        if r.returncode != 0 or len(lines) != 1:
            raise Refused(f"discover_argv exited {r.returncode} and printed "
                          f"{len(lines)} words, not one URL{DOWN}")
        try:
            return origin(lines[0])
        except ConfigError as e:
            raise Refused(f"discover_argv: {e}") from None

    def _token(self) -> str:
        path = Path(self.token_file).expanduser()
        try:
            with path.open("rb") as f:
                st = os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
                    raise Refused(f"the token file {path} must be yours and closed to "
                                  f"everyone else (chmod 600)")
                token = f.read(65536).decode("ascii").strip()
        except OSError as e:
            raise Refused(f"the token file {path} cannot be read: {e.strerror}") from None
        except UnicodeDecodeError:
            token = ""
        if not token or not token.isprintable():
            raise Refused(f"the token file {path} does not hold one line of text")
        return token

    def _context(self) -> ssl.SSLContext:
        ca = str(Path(self.ca_file).expanduser()) if self.ca_file else None
        try:
            ctx = ssl.create_default_context(cafile=ca)
        except (OSError, ssl.SSLError) as e:
            raise Refused(f"the certificate file {ca} cannot be used: "
                          f"{getattr(e, 'strerror', None) or type(e).__name__}") from None
        if ca:
            # The named certificate is trusted as itself, whether or not it
            # is an authority's or keeps to RFC 5280's form (which Python
            # checks from 3.13 on). The chain to it and the name are
            # verified all the same.
            ctx.verify_flags |= getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0x80000)
            ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        return ctx

    def _connect(self, deadline: float) -> tuple[ssl.SSLSocket, str]:
        """A verified connection. Nothing of the request has been sent."""
        fresh = self._origin is None
        if fresh:
            self._origin = self._discover()
        host, port = self._origin
        ctx = self._context()
        raw = None
        try:
            raw = socket.create_connection((host, port), timeout=max(0.1, deadline - time.monotonic()))
            if not ipaddress.ip_address(raw.getpeername()[0].split("%")[0]).is_loopback:
                raise Refused("the host's address is not on this machine")
            return ctx.wrap_socket(raw, server_hostname=self.server_name or host), host
        except (OSError, Refused) as e:
            if raw is not None:
                raw.close()
            if self.discover_argv:
                self._origin = None
                if not fresh:           # a restarted host is on a new port
                    return self._connect(deadline)
            if isinstance(e, Refused):
                raise
            if isinstance(e, ssl.SSLCertVerificationError):
                raise Refused(f"the host's certificate was not accepted: {e.verify_message}") from None
            raise Refused(f"could not connect to the host: {type(e).__name__}{DOWN}") from None

    def request(self, name: str, **values):
        """Do operation `name`; what is at its response_path."""
        op = self.operations[name]
        body = json.dumps(fill(op["body"], values)).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "Connection": "close", **PROTOCOLS[self.protocol]}
        deadline = time.monotonic() + self.timeout
        sock, host = self._connect(deadline)
        try:
            token = self._token() if self.token_file else ""
            if token:
                headers[self.header] = self.prefix + token
            conn = http.client.HTTPConnection(host)     # over the socket made above
            conn.sock = sock
            try:
                conn.request("POST", op["endpoint"], body, headers)
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                # Not conn.getresponse(): it closes the socket once the headers
                # are in, and the deadline is set on the socket.
                r = http.client.HTTPResponse(sock, method="POST")
                r.begin()
                status, text = r.status, b""
                while len(text) <= MAX_ANSWER:
                    sock.settimeout(max(0.1, deadline - time.monotonic()))
                    if time.monotonic() > deadline:
                        raise TimeoutError
                    part = r.read1(65536)
                    if not part:
                        break
                    text += part
                if r.length:            # closed before the length it promised
                    raise http.client.IncompleteRead(b"")
            except (OSError, http.client.HTTPException) as e:
                raise Unconfirmed(f"{name} was sent and no whole answer came: "
                                  f"{type(e).__name__}") from None
        finally:
            sock.close()
        try:
            doc = json.loads(text) if text.strip() else {}
        except ValueError:
            doc = None
        if not 200 <= status < 300:
            if self.discover_argv and status in (401, 403, 404):
                self._origin = None     # perhaps another host's port by now
            doc = doc if isinstance(doc, dict) else {}
            code = str(doc.get("code") or "")
            said = f"{code} {doc.get('message') or ''}".strip()
            if token:
                said = said.replace(token, "[token]")
            kind = (Unconfirmed if status in _UNSURE_STATUS or code in _UNSURE_CODE else Refused)
            raise kind(f"{name} was answered HTTP {status}{': ' + said[:300] if said else ''}")
        if doc is None and op["response_path"]:
            raise Refused(f"{name} was answered with something other than JSON")
        return dig(doc, op["response_path"])

    # --- what HostRunner asks for ------------------------------------------

    def start(self, **values) -> str:
        conv = self.request("start", **values)
        if isinstance(conv, bool) or not isinstance(conv, (str, int)) or not str(conv).strip():
            raise Refused(f"start's answer has no conversation id at "
                          f"{self.operations['start']['response_path']!r}")
        return str(conv).strip()

    def models(self) -> list | None:
        """Ids, or {"id", "label"} read through "fields"."""
        found = self.request("list_models")
        if not isinstance(found, list):
            return None
        fields = self.operations["list_models"]["fields"]
        out = []
        for m in found:
            if not isinstance(m, dict):
                out.append(str(m))
                continue
            m = {**m, **{k: dig(m, str(p)) for k, p in fields.items()}}
            if m.get("id"):
                out.append({**m, "id": str(m["id"]), "label": str(m.get("label") or m["id"])})
        return out


def main(argv=None) -> int:
    import argparse
    from . import runner as runner_lib
    ap = argparse.ArgumentParser(prog="python -m ateam.host_http", description=(
        "Check HostRunner's transport against the running host. Starts no conversation."))
    ap.add_argument("--team-dir", default=os.environ.get("ATEAM_TEAM_DIR"))
    a = ap.parse_args(argv)
    _, config, _ = runner_lib.team_runner(a.team_dir)
    config = next((c for c in (config, *((config or {}).get("runners") or {}).values())
                   if (c or {}).get("transport")), None)       # a mixed team's host runner
    if not config:
        print("this team's runner_config has no transport")
        return 2
    try:
        t = LocalHTTPS(config["transport"], timeout=float(config.get("start_timeout", 120)))
        print("ok    configuration:", ", ".join(t.operations) or "no operations")
        t0 = time.monotonic()
        t._connect(t0 + t.timeout)[0].close()
        print(f"ok    connected, certificate verified ({(time.monotonic() - t0) * 1000:.0f} ms, "
              f"discovery included)")
        if t.token_file:
            t._token()
            print("ok    token file")
        if "list_models" in t:
            t0 = time.monotonic()
            found = t.models()
            ms = (time.monotonic() - t0) * 1000
            if not found:
                print("FAIL  list_models: no models at its response_path")
                return 1
            print(f"ok    list_models: {len(found)} in {ms:.0f} ms:",
                  ", ".join(m["id"] if isinstance(m, dict) else m for m in found[:12]))
    except (ConfigError, Refused, Unconfirmed) as e:
        print("FAIL ", e)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
