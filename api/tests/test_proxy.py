"""A team server's proxy (Traefik): view, change the version, save, restart, undo."""

import base64
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core import http
from app.modules.coolify import proxy, ssh
from tests.conftest import FakeHttp
from tests.test_coolify_panel import KEY, FakeShell, _setup

C = "https://coolify.test/api/v1"
RELEASES = "https://api.github.com/repos/traefik/traefik/releases?per_page=30"
CONFIG = """name: coolify-proxy
services:
  traefik:
    container_name: coolify-proxy
    image: 'traefik:v3.7'
    restart: unless-stopped
  traefik-logrotate:
    image: 'alpine:3.24'
"""


def _fake(fake: FakeHttp, state: dict[str, Any]) -> None:
    fake.on(
        "GET",
        f"{C}/servers/srv1/proxy",
        lambda _: {"proxy_type": "TRAEFIK", "status": "running", "configuration": state["config"]},
    )

    def save(body: Any) -> Any:
        state["config"] = base64.b64decode(body["configuration"]).decode()
        return {"message": "Proxy configuration saved."}

    def restart(_: Any) -> Any:
        state["restarts"] = state.get("restarts", 0) + 1
        return {"message": "Proxy restart queued."}

    fake.on("PUT", f"{C}/servers/srv1/proxy/configuration", save)
    fake.on("POST", f"{C}/servers/srv1/proxy/restart", restart)
    fake.on("GET", f"{C}/servers", [{"uuid": "srv1", "name": "before dawn server"}])
    fake.on(
        "GET",
        RELEASES,
        [
            {"tag_name": "v3.8.1-rc1", "prerelease": True},
            {"tag_name": "v3.8.0"},
            {"tag_name": "v3.7.20"},
            {"tag_name": "v2.11.30"},
        ],
    )


def test_change_the_traefik_version_save_restart_and_undo(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    team = _setup(staff)
    state: dict[str, Any] = {"config": CONFIG}
    _fake(fake_http, state)
    base = f"/api/tools/coolify/teams/{team['id']}/servers/srv1/proxy"

    info = staff.get(base).json()
    assert (info["type"], info["status"], info["traefik"]) == ("TRAEFIK", "running", "v3.7")
    assert (info["latest"], info["latest_minor"]) == ("v3.8.0", "v3.8")  # not the rc

    new = proxy.with_traefik_tag(info["configuration"], "v3.8")
    assert "image: 'traefik:v3.8'" in new and "image: 'alpine:3.24'" in new
    r = staff.put(base, json={"configuration": new, "restart": True})
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "Proxy restart queued."
    assert "image: 'traefik:v3.8'" in state["config"]  # sent base64, saved as YAML
    assert state["restarts"] == 1
    assert r.json()["proxy"]["traefik"] == "v3.8"
    assert r.json()["proxy"]["last_change"]["replaced_traefik"] == "v3.7"

    # Undo puts the previous configuration back (and restarts).
    r = staff.post(f"{base}/undo")
    assert r.status_code == 200, r.text
    assert "image: 'traefik:v3.7'" in state["config"]
    assert state["restarts"] == 2


def test_changing_the_proxy_needs_a_superuser(
    client: TestClient, make_user: Any, login: Any, staff: TestClient, fake_http: FakeHttp
) -> None:
    team = _setup(staff)
    _fake(fake_http, {"config": CONFIG})
    make_user("ta@example.com")
    login("ta@example.com")
    base = f"/api/tools/coolify/teams/{team['id']}/servers/srv1/proxy"
    assert client.get(base).status_code == 200  # anyone can look
    assert client.put(base, json={"configuration": CONFIG}).status_code == 403
    assert client.post(f"{base}/restart").status_code == 403


def test_no_release_info_is_fine(staff: TestClient, fake_http: FakeHttp) -> None:
    team = _setup(staff)
    _fake(fake_http, {"config": CONFIG})
    fake_http.on("GET", RELEASES, http.HttpError(0, reason="offline"))
    info = staff.get(f"/api/tools/coolify/teams/{team['id']}/servers/srv1/proxy").json()
    assert info["latest"] is None and info["traefik"] == "v3.7"


def _container(
    name: str, state: dict[str, Any], labels: dict[str, str], networks: list[str]
) -> str:
    parts: tuple[Any, ...] = (f"/{name}", state, labels, {n: {} for n in networks})
    return "\t".join(json.dumps(x) for x in parts)


def test_check_sites_shows_what_traefik_serves(
    staff: TestClient, fake_http: FakeHttp, monkeypatch: pytest.MonkeyPatch
) -> None:
    team = _setup(staff)
    fake_http.on("GET", f"{C}/servers/srv1", {"uuid": "srv1", "ip": "203.0.113.5", "user": "root"})
    fake_http.on("GET", f"{C}/security/keys", [{"uuid": "k1", "private_key": KEY}])
    rule = "traefik.http.routers.https-0-abc-web.rule"
    on = {"traefik.enable": "true", "traefik.http.routers.https-0-abc-web.tls": "true"}
    plain = {
        "traefik.enable": "true",
        "traefik.http.routers.http-0-n8n.entryPoints": "http",
        "traefik.http.routers.http-0-n8n.rule": "Host(`n8n.example.org`)",
    }
    inspect = "\n".join(
        [
            _container("coolify-proxy", {"Status": "running"}, on, ["coolify", "dev-net"]),
            _container(
                "web-dev",
                {"Status": "running", "Health": {"Status": "healthy"}},
                {**on, rule: "Host(`dev.example.org`) && PathPrefix(`/`)"},
                ["dev-net"],
            ),
            _container(
                "web-prod",
                {"Status": "running", "Health": {"Status": "unhealthy", "FailingStreak": 4000}},
                {**on, rule: "Host(`example.org`)"},
                ["coolify"],
            ),
            _container(
                "web-staging",
                {"Status": "running"},
                {**on, rule: "Host(`staging.example.org`)"},
                ["staging-net"],
            ),
            _container("n8n", {"Status": "running"}, plain, ["coolify"]),
            _container("db", {"Status": "running"}, {"coolify.type": "database"}, ["dev-net"]),
            _container(
                "bad", {"Status": "running"}, {**on, rule: "Host(`$(reboot)`)"}, ["coolify"]
            ),
        ]
    )
    shell = FakeShell(
        {
            "docker inspect": (0, inspect),
            "curl": (
                0,
                "dev.example.org 200 ok\nexample.org 503 default\n"
                "staging.example.org 000 unknown\nn8n.example.org 200 unknown\n",
            ),
            # The access log: prod never answered well; dev did, through its own route.
            "access.log": (
                0,
                "- SINCE 2026-11-18T00:00:00Z 0 -\n"
                "example.org R 2026-11-20T10:00:00Z 503 catchall@file\n"
                "example.org R 2026-12-01T14:40:00Z 503 catchall@file\n"
                "dev.example.org R 2026-12-01T14:40:00Z 200 https-0-abc@docker\n"
                "dev.example.org OK 2026-12-01T14:40:00Z 200 https-0-abc@docker\n",
            ),
        }
    )
    monkeypatch.setattr(ssh, "connect", lambda target: shell)

    r = staff.get(f"/api/tools/coolify/teams/{team['id']}/servers/srv1/proxy/sites")
    assert r.status_code == 200, r.text
    assert r.json()["proxy_networks"] == ["coolify", "dev-net"]
    assert r.json()["log_since"] == "2026-11-18T00:00:00Z"
    got = {c["name"]: c for c in r.json()["containers"]}
    assert set(got) == {"web-dev", "web-prod", "web-staging", "n8n", "bad"}  # Traefik routes these

    def answer(name: str) -> tuple[Any, ...]:
        (site,) = got[name]["sites"]
        return site["host"], site["status"], site["cert_ok"]

    assert got["web-dev"]["served"] is True
    assert answer("web-dev") == ("dev.example.org", 200, True)
    dev_ok = got["web-dev"]["sites"][0]["last_ok"]
    assert dev_ok == {"at": "2026-12-01T14:40:00Z", "status": 200, "router": "https-0-abc@docker"}
    # Unhealthy: Traefik skips it, so its site gets the catch-all 503 and default cert.
    assert got["web-prod"]["served"] is False
    assert (got["web-prod"]["health"], got["web-prod"]["failing_streak"]) == ("unhealthy", 4000)
    assert answer("web-prod") == ("example.org", 503, False)
    prod = got["web-prod"]["sites"][0]
    assert [v["status"] for v in prod["recent"]] == [503, 503] and prod["last_ok"] is None
    # Not on any of the proxy's networks: Traefik can't reach it.
    staging = got["web-staging"]
    assert (staging["served"], staging["on_proxy_network"]) == (False, False)
    assert staging["missing_networks"] == ["staging-net"]
    assert answer("web-staging") == ("staging.example.org", None, None)
    # A site with only a plain-http route is asked over http (no certificate to check).
    assert answer("n8n") == ("n8n.example.org", 200, None)
    assert got["n8n"]["sites"][0]["https"] is False and got["web-dev"]["sites"][0]["https"]
    (asks,) = [c for c in shell.commands if "curl" in c]
    assert "ask n8n.example.org http &" in asks and "ask dev.example.org https &" in asks
    # Only time, status and route come back from the access log.
    (history,) = [c for c in shell.commands if "access.log" in c]
    assert "RequestHost" in history and "ClientAddr" not in history
    # A host that isn't a plain hostname is never put in a command.
    assert got["bad"]["sites"] == []
    assert not any("reboot" in c for c in shell.commands)
    assert shell.closed


def test_proxy_logs(
    staff: TestClient, fake_http: FakeHttp, monkeypatch: pytest.MonkeyPatch
) -> None:
    team = _setup(staff)
    fake_http.on("GET", f"{C}/servers/srv1", {"uuid": "srv1", "ip": "203.0.113.5", "user": "root"})
    fake_http.on("GET", f"{C}/security/keys", [{"uuid": "k1", "private_key": KEY}])
    shell = FakeShell({"docker logs": (0, "2026-12-01T14:39:01Z ERR something")})
    monkeypatch.setattr(ssh, "connect", lambda target: shell)
    r = staff.get(f"/api/tools/coolify/teams/{team['id']}/servers/srv1/proxy/logs?lines=50")
    assert r.status_code == 200, r.text
    assert "ERR something" in r.json()["logs"]
    assert shell.commands == ["docker logs --tail 50 --timestamps coolify-proxy 2>&1"]
