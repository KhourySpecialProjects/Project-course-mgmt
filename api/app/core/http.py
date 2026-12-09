"""A small helper for calling outside services' JSON APIs (GitHub, Linear, Coolify, ...).

    from app.core import http

    repo = http.request_json("GET", "https://api.github.com/repos/org/name", headers={...})

It uses only the standard library, and keeps connections open between calls
(see below). Tests swap ``request_json`` for a fake with
pytest's ``monkeypatch`` so they never touch the network (see tests/test_teams.py).

Error handling:

- ``HttpError`` means the request failed: the service answered with an error
  status, or couldn't be reached at all (``status == 0``). Integration code
  catches it and turns it into a helpful ``ExternalServiceError``.
- ``ExternalServiceError`` carries a message that is safe to show to the user.
  Never put a token or key in it.
"""

import http.client
import json
import ssl
import threading
import time
import urllib.parse
from typing import Any

USER_AGENT = "course-workbench"
DEFAULT_TIMEOUT_SECONDS = 20.0


class ExternalServiceError(Exception):
    """An outside service refused or failed. ``str(err)`` is shown to the user as-is."""


class HttpError(Exception):
    def __init__(self, status: int, body: Any = None, reason: str = "") -> None:
        # HTTP status code, or 0 if the service couldn't be reached.
        self.status = status
        # Parsed JSON body of the error response (or its text, or None).
        self.body = body
        self.reason = reason
        super().__init__(f"HTTP {status} {reason}".strip())

    def detail(self) -> str:
        """The most useful human-readable bit of the error response."""
        body = self.body
        if isinstance(body, dict):
            parts = [str(body["message"])] if body.get("message") else []
            for e in body.get("errors") or []:
                if isinstance(e, dict) and e.get("message"):
                    parts.append(str(e["message"]))
            if parts:
                return ": ".join(parts)
        if isinstance(body, str) and body.strip():
            return body.strip()[:300]
        return self.reason or f"HTTP {self.status}"


def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: Any = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> Any:
    """Send a request (with ``body`` as JSON, if given) and return the parsed JSON response."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise HttpError(0, reason=f"Not an http(s) address: {url}")

    all_headers = {"Accept": "application/json", "User-Agent": USER_AGENT, **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        all_headers["Content-Type"] = "application/json"

    for _ in range(MAX_REDIRECTS + 1):
        try:
            status, reason, location, raw = _send(method, url, all_headers, data, timeout)
        except (http.client.HTTPException, TimeoutError, OSError) as err:
            raise HttpError(0, reason=str(err) or type(err).__name__) from None
        if status in (301, 302, 303, 307, 308) and location and method in ("GET", "HEAD"):
            url = urllib.parse.urljoin(url, location)
            continue
        if status >= 400:
            raise HttpError(status, _parse(raw), reason)
        return _parse(raw)
    raise HttpError(0, reason="Too many redirects")


# --- keeping connections open -------------------------------------------------------
#
# Opening a connection (TCP and TLS) to GitHub, Coolify, or Linear takes about as long
# as the request itself, so each thread keeps one open connection per service and
# reuses it. A reused connection the service has meanwhile closed is retried once on
# a new one, but only for reads: a change (POST, PATCH, ...) is never sent twice, and
# only goes over a connection that was used moments ago (or a new one).

MAX_REDIRECTS = 3
_REUSE_FOR_READS = 50.0  # seconds a connection may sit idle and still be used for a GET
_REUSE_FOR_WRITES = 4.0
_local = threading.local()
_tls = ssl.create_default_context()


def _connections() -> dict[tuple[str, str, int], tuple[http.client.HTTPConnection, float]]:
    pool = getattr(_local, "pool", None)
    if pool is None:
        pool = _local.pool = {}
    return pool


def _send(
    method: str, url: str, headers: dict[str, str], data: bytes | None, timeout: float
) -> tuple[int, str, str | None, bytes]:
    parts = urllib.parse.urlsplit(url)
    https = parts.scheme == "https"
    host = parts.hostname or ""
    port = parts.port or (443 if https else 80)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    key = (parts.scheme, host, port)
    pool = _connections()
    reads = method in ("GET", "HEAD")
    for attempt in (1, 2):
        conn, last_used = pool.pop(key, (None, 0.0))
        idle = time.monotonic() - last_used
        if conn is not None and idle > (_REUSE_FOR_READS if reads else _REUSE_FOR_WRITES):
            conn.close()
            conn = None
        reused = conn is not None
        if conn is None:
            conn = (
                http.client.HTTPSConnection(host, port, timeout=timeout, context=_tls)
                if https
                else http.client.HTTPConnection(host, port, timeout=timeout)
            )
        else:
            conn.timeout = timeout
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
        except (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError):
            conn.close()
            if reused and reads and attempt == 1:
                continue  # the service had closed the idle connection: try a new one
            raise
        except BaseException:
            conn.close()
            raise
        if resp.will_close:
            conn.close()
        else:
            pool[key] = (conn, time.monotonic())
        return resp.status, str(resp.reason or ""), resp.getheader("Location"), raw
    raise http.client.RemoteDisconnected("The connection was closed")


PUBLIC_IP_URL = "https://api.ipify.org?format=json"
_public_ip: tuple[float, str] | None = None


def public_ip() -> str | None:
    """This server's public IP address, as outside services see it (best effort, cached).

    For error messages like "add 203.0.113.7 to Coolify's Allowed IPs". None if it
    can't be found out quickly. Nothing is sent but the request itself.
    """
    global _public_ip
    if _public_ip is not None and time.monotonic() - _public_ip[0] < 600:
        return _public_ip[1]
    try:
        data = request_json("GET", PUBLIC_IP_URL, timeout=4)
    except Exception:  # noqa: BLE001 - only a hint for a message; never fail because of it
        return None
    ip = data.get("ip") if isinstance(data, dict) else None
    if not isinstance(ip, str) or not ip:
        return None
    _public_ip = (time.monotonic(), ip)
    return ip


def _parse(raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode(errors="replace")[:1000]
