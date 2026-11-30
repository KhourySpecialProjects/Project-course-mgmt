"""Setting up a team's server, and finding and removing leftovers on one."""

import json
from typing import Any
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.modules.coolify import servers, ssh
from tests.conftest import FakeHttp
from tests.test_coolify_panel import KEY, FakeShell, _fake_coolify, _setup, _start

C = "https://coolify.test/api/v1"
DO = "https://api.digitalocean.com/v2"
DH = "https://api.dreamhost.com/"


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(servers, "POLL_SECONDS", 0)
    monkeypatch.setattr(servers, "_wait_for_ssh", lambda host, port, log: None)


@pytest.fixture
def shell(monkeypatch: pytest.MonkeyPatch) -> FakeShell:
    fake = FakeShell({})
    monkeypatch.setattr(ssh, "connect", lambda target: fake)
    return fake


def _body(fake: FakeHttp, method: str, url: str) -> Any:
    return next(b for m, u, b, _ in fake.calls if m == method and u == url)


def _dreamhost(cmd: str, **params: str) -> str:
    return f"{DH}?{urlencode({'key': 'dh-key', 'cmd': cmd, 'format': 'json', **params})}"


def test_sets_up_a_new_team_server(staff: TestClient, fake_http: FakeHttp) -> None:
    team = _setup(staff)
    staff.put("/api/credentials/me/digitalocean_token", json={"value": "dop_v1_secret"})
    staff.put("/api/credentials/system/dreamhost_api_key", json={"value": "dh-key"})
    staff.put("/api/credentials/system/dns_zone", json={"value": "cs4535.cloud"})
    fake_http.on("GET", f"{C}/team", {"id": 9, "name": "Before Dawn Practicum Team"})
    # Only a GitHub App's key so far, so the workbench makes the server key.
    fake_http.on(
        "GET", f"{C}/security/keys", [{"uuid": "k-gh", "name": "github-app-x", "private_key": KEY}]
    )
    fake_http.on("POST", f"{C}/security/keys", {"uuid": "k1"})
    fake_http.on("GET", f"{DO}/droplets?per_page=200", {"droplets": []})
    fake_http.on("GET", f"{DO}/account/keys?per_page=200", {"ssh_keys": []})
    fake_http.on("POST", f"{DO}/account/keys", {"ssh_key": {"id": 77}})
    fake_http.on(
        "POST",
        f"{DO}/droplets",
        {"droplet": {"id": 555, "name": "before-dawn", "status": "new", "networks": {"v4": []}}},
    )
    up = {"type": "public", "ip_address": "203.0.113.50"}
    fake_http.on(
        "GET",
        f"{DO}/droplets/555",
        {
            "droplet": {
                "id": 555,
                "name": "before-dawn",
                "status": "active",
                "networks": {"v4": [up]},
            }
        },
    )
    fake_http.on("GET", f"{C}/servers", [])
    fake_http.on("POST", f"{C}/servers", {"uuid": "srv9"})
    fake_http.on("GET", f"{C}/servers/srv9", {"uuid": "srv9", "settings": {"is_usable": True}})
    fake_http.on("GET", _dreamhost("dns-list_records"), {"result": "success", "data": []})
    add = _dreamhost(
        "dns-add_record",
        record="before-dawn.cs4535.cloud",
        type="A",
        value="203.0.113.50",
        comment="Added by Course Workbench",
    )
    fake_http.on("GET", add, {"result": "success", "data": "record_added"})

    r = staff.post(
        f"/api/tools/coolify/teams/{team['id']}/setup-server",
        json={"region": "nyc3", "size": "s-2vcpu-4gb", "dns_name": "before-dawn"},
    )
    assert r.status_code == 202, r.text
    job = staff.get(f"/api/tools/coolify/teams/{team['id']}/jobs/{r.json()['id']}").json()
    assert job["status"] == "succeeded", job
    assert job["server_uuid"] == "srv9"
    assert "Made a new SSH key" in job["log"]
    assert "Added DNS: before-dawn.cs4535.cloud → 203.0.113.50" in job["log"]

    key = _body(fake_http, "POST", f"{C}/security/keys")
    assert key["name"] == "course-workbench"
    assert "PRIVATE KEY" in key["private_key"]
    droplet = _body(fake_http, "POST", f"{DO}/droplets")
    assert droplet == {
        "name": "before-dawn",
        "region": "nyc3",
        "size": "s-2vcpu-4gb",
        "image": "ubuntu-24-04-x64",
        "ssh_keys": [77],
        "tags": ["course-workbench", "before-dawn"],
        "monitoring": True,
    }
    added = _body(fake_http, "POST", f"{C}/servers")
    assert (added["ip"], added["private_key_uuid"], added["instant_validate"]) == (
        "203.0.113.50",
        "k1",
        True,
    )
    teams = staff.get("/api/teams").json()
    link = next(x for x in teams[0]["links"] if x["service_id"] == "coolify")
    assert link["label"] == "before-dawn · 203.0.113.50"
    assert "dop_v1_secret" not in json.dumps(job)


def test_setting_up_servers_needs_a_superuser(
    client: TestClient, make_user: Any, login: Any, staff: TestClient
) -> None:
    team = _setup(staff)
    make_user("ta@example.com")
    login("ta@example.com")
    r = client.post(
        f"/api/tools/coolify/teams/{team['id']}/setup-server",
        json={"region": "nyc3", "size": "s-1vcpu-1gb"},
    )
    assert r.status_code == 403


def test_finds_leftovers_and_removes_only_what_was_picked(
    staff: TestClient, fake_http: FakeHttp, shell: FakeShell
) -> None:
    team = _setup(staff)
    _fake_coolify(fake_http)
    fake_http.on("GET", f"{C}/security/keys", [{"uuid": "k1", "private_key": KEY}])
    containers = [
        {
            "Names": "old-demo",
            "Image": "nginx",
            "State": "exited",
            "Status": "Exited 3 weeks ago",
            "Labels": "com.docker.compose.project=demo",
        },
        {
            "Names": "app2-123",
            "Image": "ssa",
            "State": "exited",
            "Status": "Exited",
            "Labels": "coolify.managed=true",
        },
        {
            "Names": "dokploy-traefik",
            "Image": "traefik",
            "State": "exited",
            "Status": "Exited",
            "Labels": "",
        },
        {"Names": "web", "Image": "ssa", "State": "running", "Status": "Up", "Labels": ""},
    ]
    shell.answers.update(
        {
            "docker ps -a": (0, "\n".join(json.dumps(c) for c in containers)),
            "docker network ls": (
                0,
                "\n".join(
                    json.dumps({"Name": n, "Driver": "bridge"})
                    for n in ["bridge", "coolify", "old-net", "app1", "dokploy-network"]
                ),
            ),
            "docker network inspect old-net": (0, "0\n"),
            "docker network inspect app1": (0, "0\n"),
            "docker network inspect dokploy-network": (0, "0\n"),
            "docker volume ls": (0, "pgdata-old\n"),
            "docker info": (0, "inactive\n"),
            "test -d /etc/dokploy": (0, "12M\n"),
            "docker system df": (
                0,
                json.dumps({"Type": "Images", "Size": "4GB", "Reclaimable": "2GB"}),
            ),
        }
    )

    job = _start(staff, team, "leftovers_scan")
    assert job["status"] == "succeeded", job
    items = {(i["kind"], i["id"]): i for i in job["result"]["items"]}
    assert set(items) == {
        ("container", "old-demo"),
        ("container", "app2-123"),
        ("container", "dokploy-traefik"),
        ("network", "old-net"),
        ("network", "app1"),
        ("network", "dokploy-network"),
        ("volume", "pgdata-old"),
        ("path", "/etc/dokploy"),
    }
    assert items[("container", "old-demo")]["suggested"] is True
    assert items[("container", "app2-123")]["suggested"] is False  # a Coolify app's
    assert items[("network", "app1")]["suggested"] is False  # the app still exists
    assert items[("volume", "pgdata-old")]["suggested"] is False  # may hold data
    assert items[("path", "/etc/dokploy")]["group"] == "Dokploy"

    r = staff.post(
        f"/api/tools/coolify/teams/{team['id']}/servers/srv1/leftovers/remove",
        json={
            "items": [
                {"kind": "network", "id": "old-net"},
                {"kind": "path", "id": "/etc/dokploy"},
                {"kind": "path", "id": "/etc"},  # not found by the scan: never removed
            ]
        },
    )
    assert r.status_code == 202, r.text
    removal = staff.get(f"/api/tools/coolify/teams/{team['id']}/jobs/{r.json()['id']}").json()
    assert removal["status"] == "succeeded", removal
    assert {(x["kind"], x["id"]) for x in removal["result"]["removed"]} == {
        ("network", "old-net"),
        ("path", "/etc/dokploy"),
    }
    assert any("docker network rm old-net" in c for c in shell.commands)
    assert any("rm -rf /etc/dokploy" in c for c in shell.commands)
    assert not any(c.strip() == "rm -rf /etc" for c in shell.commands)


def test_a_team_with_a_server_isnt_given_a_second_by_accident(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    team = _setup(staff)
    staff.put("/api/credentials/me/digitalocean_token", json={"value": "dop_v1_secret"})
    fake_http.on(
        "GET", f"{C}/servers", [{"uuid": "srv1", "name": "nimbus server", "ip": "137.184.197.89"}]
    )
    r = staff.post(
        f"/api/tools/coolify/teams/{team['id']}/setup-server",
        json={"region": "nyc1", "size": "s-2vcpu-4gb"},
    )
    assert r.status_code == 409
    assert "already has a server (nimbus server, 137.184.197.89)" in r.json()["detail"]
    assert not any(u.endswith("/droplets") for m, u, *_ in fake_http.calls if m == "POST")


def test_droplet_names_match_loosely() -> None:
    assert servers._same_name("BeforeDawn", "before-dawn")
    assert servers._same_name("Nimbus", "nimbus")
    assert not servers._same_name("Nimbus", "nimbus-2")


def test_unused_images_are_listed_and_only_safe_ones_ticked() -> None:
    from app.modules.coolify import leftovers

    shell = FakeShell(
        {
            "docker ps -aq": (0, "sha256:aaa111\n"),
            "docker images": (
                0,
                "\n".join(
                    json.dumps(i)
                    for i in [
                        {"Repository": "in-use", "Tag": "1", "ID": "aaa111", "Size": "1MB"},
                        {
                            "Repository": "anchore/grype",
                            "Tag": "latest",
                            "ID": "bbb222",
                            "Size": "200MB",
                        },
                        {
                            "Repository": "o84ikqlyo1jujefx3aj2gtvs",
                            "Tag": "abc",
                            "ID": "ccc333",
                            "Size": "50MB",
                        },
                        {
                            "Repository": "pbznqvue7hf9rqkv4p3fujjz_backend",
                            "Tag": "old",
                            "ID": "ddd444",
                            "Size": "90MB",
                        },
                        {"Repository": "postgres", "Tag": "15", "ID": "eee555", "Size": "300MB"},
                    ]
                ),
            ),
        }
    )
    items = leftovers._unused_images(shell, lambda _: None, {"pbznqvue7hf9rqkv4p3fujjz"})
    ticked = {i["id"]: i["suggested"] for i in items}
    assert ticked == {
        "anchore/grype:latest": True,  # the workbench's scanner
        "o84ikqlyo1jujefx3aj2gtvs:abc": True,  # an app that no longer exists
        "pbznqvue7hf9rqkv4p3fujjz_backend:old": False,  # kept to roll back a live app
        "postgres:15": False,
    }
