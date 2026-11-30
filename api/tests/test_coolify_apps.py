"""New app: create (and deploy) an app in a team's Coolify, and its DNS record."""

from typing import Any
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from app.core import http
from tests.conftest import FakeHttp
from tests.test_coolify_panel import _setup

C = "https://coolify.test/api/v1"
DH = "https://api.dreamhost.com/"


def _dreamhost(cmd: str, **params: str) -> str:
    return f"{DH}?{urlencode({'key': 'dh-secret-key', 'cmd': cmd, 'format': 'json', **params})}"


def _coolify(
    fake: FakeHttp, *, readable: list[str], existing: list[dict[str, Any]] | None = None
) -> None:
    fake.on(
        "GET",
        f"{C}/applications",
        existing
        if existing is not None
        else [{"uuid": "a0", "name": "ssa dev", "git_repository": "org/ssa-portal"}],
    )
    fake.on(
        "GET",
        f"{C}/servers",
        [{"uuid": "srv1", "ip": "203.0.113.9", "settings": {"is_usable": True}}],
    )
    fake.on("GET", f"{C}/projects", [])
    fake.on("POST", f"{C}/projects", {"uuid": "p1"})
    fake.on("GET", f"{C}/projects/p1/environments", [])
    fake.on("POST", f"{C}/projects/p1/environments", {"uuid": "e1"})
    fake.on("GET", f"{C}/github-apps", [{"id": 34, "uuid": "gh-app-1", "name": "before-dawn-app"}])
    fake.on(
        "GET",
        f"{C}/github-apps/34/repositories",
        {"repositories": [{"full_name": r} for r in readable]},
    )
    fake.on("POST", f"{C}/applications/private-github-app", {"uuid": "app1"})
    fake.on("POST", f"{C}/applications/public", {"uuid": "app2"})
    fake.on("PATCH", f"{C}/applications/app1/envs/bulk", {"message": "ok"})
    fake.on("PATCH", f"{C}/applications/app2/envs/bulk", {"message": "ok"})
    fake.on("POST", f"{C}/deploy?uuid=app1", {"deployments": [{"deployment_uuid": "d1"}]})
    fake.on("POST", f"{C}/deploy?uuid=app2", {"deployments": [{"deployment_uuid": "d2"}]})


def _body(fake: FakeHttp, method: str, url: str) -> Any:
    return next(b for m, u, b, _ in fake.calls if m == method and u == url)


SPEC = {
    "name": "{team} activity",
    "repo_source": "project",
    "build_pack": "nixpacks",
    "port": "3000",
    "domain": "{team}-act.cs4535.cloud",
    "env": "NODE_ENV=production\n# a comment\nAPI_KEY='abc'",
    "build_env": "NEXT_PUBLIC_URL=https://x",
}


def test_creates_the_app_from_the_teams_project_with_its_github_app(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    team = _setup(staff)
    staff.put("/api/credentials/system/dreamhost_api_key", json={"value": "dh-secret-key"})
    staff.put("/api/credentials/system/dns_zone", json={"value": "cs4535.cloud"})
    _coolify(fake_http, readable=["org/ssa-portal"])
    fake_http.on("GET", _dreamhost("dns-list_records"), {"result": "success", "data": []})
    add = _dreamhost(
        "dns-add_record",
        record="before-dawn-act.cs4535.cloud",
        type="A",
        value="203.0.113.9",
        comment="Added by Course Workbench",
    )
    fake_http.on("GET", add, {"result": "success", "data": "record_added"})

    r = staff.post(f"/api/tools/coolify/teams/{team['id']}/apps", json=SPEC)
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["name"] == "before-dawn activity"
    assert app["repository"] == "org/ssa-portal"
    assert app["source"] == "github-app"
    assert app["deployment_uuid"] == "d1"
    assert app["domain"] == "https://before-dawn-act.cs4535.cloud"
    assert app["notes"] == [
        "Added DNS: before-dawn-act.cs4535.cloud → 203.0.113.9 (it can take a few minutes to work)."
    ]

    created = _body(fake_http, "POST", f"{C}/applications/private-github-app")
    assert created["github_app_uuid"] == "gh-app-1"
    assert created["git_repository"] == "org/ssa-portal"
    assert created["server_uuid"] == "srv1"
    assert created["project_uuid"] == "p1"
    assert created["environment_name"] == "production"
    assert created["domains"] == "https://before-dawn-act.cs4535.cloud"
    assert created["instant_deploy"] is False
    variables = _body(fake_http, "PATCH", f"{C}/applications/app1/envs/bulk")["data"]
    assert variables == [
        {"key": "NODE_ENV", "value": "production", "is_runtime": True, "is_buildtime": True},
        {"key": "API_KEY", "value": "abc", "is_runtime": True, "is_buildtime": True},
        {"key": "NEXT_PUBLIC_URL", "value": "https://x", "is_runtime": False, "is_buildtime": True},
    ]
    assert "dh-secret-key" not in r.text


def test_a_repo_the_github_app_cant_read_is_added_as_public(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    team = _setup(staff)
    _coolify(fake_http, readable=[])
    # GitHub hides it from anyone without access: it's private (or doesn't exist).
    fake_http.on("GET", "https://api.github.com/repos/org/starter", http.HttpError(404))
    spec = {
        **SPEC,
        "repo_source": "url",
        "repo_url": "https://github.com/org/starter",
        "domain": "",
    }
    r = staff.post(f"/api/tools/coolify/teams/{team['id']}/apps", json=spec)
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "public"
    assert "can't read org/starter" in r.json()["notes"][0]
    assert _body(fake_http, "POST", f"{C}/applications/public")["git_repository"] == (
        "https://github.com/org/starter"
    )


def test_running_it_again_doesnt_make_a_second_app(staff: TestClient, fake_http: FakeHttp) -> None:
    team = _setup(staff)
    existing = [
        {"uuid": "a0", "name": "ssa dev", "git_repository": "org/ssa-portal"},
        {"uuid": "a9", "name": "before-dawn activity", "git_repository": "org/ssa-portal"},
    ]
    _coolify(fake_http, readable=["org/ssa-portal"], existing=existing)
    r = staff.post(f"/api/tools/coolify/teams/{team['id']}/apps", json={**SPEC, "domain": ""})
    assert r.status_code == 201, r.text
    assert r.json()["already_existed"] is True
    assert r.json()["app_uuid"] == "a9"
    assert not any(u.endswith("/applications/private-github-app") for _, u, *_ in fake_http.calls)


def test_bad_variables_are_explained(staff: TestClient) -> None:
    team = _setup(staff)
    r = staff.post(
        f"/api/tools/coolify/teams/{team['id']}/apps", json={**SPEC, "env": "NOT A VARIABLE"}
    )
    assert r.status_code == 422
    assert "Line 1: write each variable as NAME=value" in r.text


def test_dns_records(staff: TestClient, fake_http: FakeHttp) -> None:
    staff.put("/api/credentials/system/dreamhost_api_key", json={"value": "dh-secret-key"})
    staff.put("/api/credentials/system/dns_zone", json={"value": "cs4535.cloud"})
    listing = {
        "result": "success",
        "data": [
            {
                "zone": "cs4535.cloud",
                "record": "coolify.cs4535.cloud",
                "type": "A",
                "value": "64.227.24.251",
                "editable": "1",
            },
            {
                "zone": "other.org",
                "record": "x.other.org",
                "type": "A",
                "value": "1.2.3.4",
                "editable": "1",
            },
        ],
    }
    fake_http.on("GET", _dreamhost("dns-list_records"), listing)
    r = staff.get("/api/tools/dns/records")
    assert r.status_code == 200, r.text
    assert [x["record"] for x in r.json()["records"]] == ["coolify.cs4535.cloud"]

    add = _dreamhost(
        "dns-add_record", record="demo.cs4535.cloud", type="A", value="203.0.113.5", comment=""
    )
    fake_http.on("GET", add, {"result": "success", "data": "record_added"})
    r = staff.post(
        "/api/tools/dns/records", json={"name": "demo", "type": "A", "value": "203.0.113.5"}
    )
    assert r.status_code == 201, r.text

    bad = _dreamhost(
        "dns-add_record", record="coolify.cs4535.cloud", type="A", value="1.1.1.1", comment=""
    )
    fake_http.on("GET", bad, {"result": "error", "data": "record_already_exists_remove_first"})
    r = staff.post(
        "/api/tools/dns/records", json={"name": "coolify", "type": "A", "value": "1.1.1.1"}
    )
    assert r.status_code == 502
    assert r.json()["detail"] == "A record with that name already exists. Remove it first."
    assert "dh-secret-key" not in r.text


def test_a_public_repo_gets_no_warning(staff: TestClient, fake_http: FakeHttp) -> None:
    team = _setup(staff)
    _coolify(fake_http, readable=[])
    fake_http.on("GET", "https://api.github.com/repos/org/starter", {"private": False})
    spec = {
        **SPEC,
        "repo_source": "url",
        "repo_url": "https://github.com/org/starter",
        "domain": "",
    }
    r = staff.post(f"/api/tools/coolify/teams/{team['id']}/apps", json=spec)
    assert r.status_code == 201, r.text
    assert (r.json()["source"], r.json()["notes"]) == ("public", [])
