"""RepoPulse: each team card links to the team's repository (or collection) in RepoPulse."""

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core import http
from app.modules.repopulse import client as repopulse
from tests.conftest import FakeHttp

RP = "https://repopulse.test/api/v1"
C = "https://coolify.test/api/v1"
COLLECTIONS = f"{RP}/collections?limit=100&offset=0"


@pytest.fixture(autouse=True)
def _forget_tokens() -> Iterator[None]:
    repopulse._tokens.clear()
    yield
    repopulse._tokens.clear()


def _keys(client: TestClient) -> None:
    client.put("/api/credentials/system/repopulse_url", json={"value": "repopulse.test/"})
    client.put("/api/credentials/me/repopulse_email", json={"value": "ta@example.edu"})
    client.put("/api/credentials/me/repopulse_password", json={"value": "rp-secret-password"})


def _login(fake: FakeHttp, token: str = "jwt-one") -> None:
    fake.on("POST", f"{RP}/auth/login", {"access_token": token, "token_type": "bearer"})


def _repos(fake: FakeHttp, collection_id: str, repos: list[dict[str, Any]]) -> None:
    fake.on(
        "GET",
        f"{RP}/collections/{collection_id}/repos?limit=100&offset=0",
        {"items": repos, "total": len(repos)},
    )


def _team(client: TestClient, name: str, links: list[dict[str, Any]] | None = None) -> int:
    r = client.post("/api/teams", json={"name": name, "links": links or []})
    assert r.status_code == 201, r.text
    team_id: int = r.json()["id"]
    return team_id


def test_links_the_repo_the_team_deploys(staff: TestClient, fake_http: FakeHttp) -> None:
    _keys(staff)
    staff.put("/api/credentials/system/coolify_url", json={"value": "https://coolify.test"})
    team_id = _team(
        staff,
        "Before Dawn",
        [{"service_id": "github", "url": "https://github.com/org/BeforeDawnArchitecturePatterns"}],
    )
    staff.put(
        f"/api/teams/{team_id}/credentials/coolify_team_token",
        json={"value": "1|team-token-abcdefgh"},
    )
    fake_http.on("GET", f"{C}/applications", [{"uuid": "a1", "git_repository": "org/ssa-portal"}])
    _login(fake_http)
    fake_http.on("GET", COLLECTIONS, {"items": [{"id": "c1", "name": "Fall 2026"}], "total": 1})
    _repos(
        fake_http,
        "c1",
        [
            {
                "id": "r-patterns",
                "name": "BeforeDawnArchitecturePatterns",
                "github_url": "https://github.com/org/BeforeDawnArchitecturePatterns",
            },
            {
                "id": "r-ssa",
                "name": "ssa-portal",
                "github_url": "https://github.com/Org/SSA-Portal.git",
            },
        ],
    )

    r = staff.post(f"/api/teams/{team_id}/services/repopulse")
    assert r.status_code == 200, r.text
    link = next(x for x in r.json()["team"]["links"] if x["service_id"] == "repopulse")
    assert link["url"] == "https://repopulse.test/repos/r-ssa"
    assert link["label"] == "RepoPulse · ssa-portal"

    # Signed in once with the saved login, then read with the token; nothing was changed.
    login = [c for c in fake_http.calls if c[1].endswith("/auth/login")]
    assert len(login) == 1
    assert login[0][2] == {"email": "ta@example.edu", "password": "rp-secret-password"}
    reads = [c for c in fake_http.calls if c[1].startswith(RP) and "/auth/" not in c[1]]
    assert {c[0] for c in reads} == {"GET"}
    assert all(c[3]["Authorization"] == "Bearer jwt-one" for c in reads)
    assert "rp-secret-password" not in r.text


def test_falls_back_to_a_collection_named_after_the_team(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    _keys(staff)
    _login(fake_http)
    fake_http.on(
        "GET",
        COLLECTIONS,
        [{"id": "c1", "name": "Katsura Sharks"}, {"id": "c2", "name": "Before Dawn Team"}],
    )
    team_id = _team(staff, "Before Dawn")

    r = staff.post(f"/api/teams/{team_id}/connect")
    assert r.status_code == 200, r.text
    outcomes = {x["service_id"]: x["outcome"] for x in r.json()["results"]}
    assert outcomes["repopulse"] == "linked"
    link = next(x for x in r.json()["team"]["links"] if x["service_id"] == "repopulse")
    assert link["url"] == "https://repopulse.test/collections/c2"


def test_add_team_form_finds_a_repo_by_name(staff: TestClient, fake_http: FakeHttp) -> None:
    _keys(staff)
    _login(fake_http)
    fake_http.on("GET", COLLECTIONS, {"items": [{"id": "c1", "name": "Fall 2026"}]})
    _repos(
        fake_http,
        "c1",
        [{"id": "r9", "name": "Nimbus", "github_url": "https://github.com/o/Nimbus"}],
    )

    services = staff.get("/api/teams/lookup", params={"name": "Nimbus"}).json()["services"]
    found = next(s for s in services if s["service_id"] == "repopulse")["found"]
    assert found["url"] == "https://repopulse.test/repos/r9"


def test_wrong_login_is_explained_and_nothing_is_linked(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    _keys(staff)
    fake_http.on("POST", f"{RP}/auth/login", http.HttpError(401, {"detail": "Bad credentials"}))
    team_id = _team(staff, "Before Dawn")

    r = staff.post(f"/api/teams/{team_id}/services/repopulse")
    assert r.status_code == 502
    assert "didn't accept your email and password" in r.json()["detail"]
    team = next(t for t in staff.get("/api/teams").json() if t["id"] == team_id)
    assert team["links"] == []


def test_an_expired_token_signs_in_again(staff: TestClient, fake_http: FakeHttp) -> None:
    _keys(staff)
    repopulse._tokens[("https://repopulse.test", "ta@example.edu")] = (time.monotonic(), "old-jwt")
    _login(fake_http, "new-jwt")
    seen: list[str] = []

    def collections(_: Any) -> Any:
        auth = fake_http.calls[-1][3]["Authorization"]
        seen.append(auth)
        if auth == "Bearer old-jwt":
            raise http.HttpError(401, {"detail": "Token expired"})
        return [{"id": "c1", "name": "Before Dawn"}]

    fake_http.on("GET", COLLECTIONS, collections)
    team_id = _team(staff, "Before Dawn")

    r = staff.post(f"/api/teams/{team_id}/services/repopulse")
    assert r.status_code == 200, r.text
    assert seen == ["Bearer old-jwt", "Bearer new-jwt"]


def test_not_set_up_until_its_keys_are_added(staff: TestClient) -> None:
    status = staff.get("/api/tools/repopulse/status").json()
    assert status["configured"] is False
    assert [c["key"] for c in status["credentials"]] == [
        "repopulse_url",
        "repopulse_email",
        "repopulse_password",
    ]


def test_url_and_repo_name_helpers() -> None:
    assert repopulse.base_url(" repopulse.cs4535.cloud/ ") == "https://repopulse.cs4535.cloud"
    assert repopulse.base_url("https://rp.test/api/v1/") == "https://rp.test"
    assert repopulse.github_full_name("https://github.com/Org/Repo.git") == "org/repo"
    assert repopulse.github_full_name("git@github.com:Org/Repo.git") == "org/repo"
    assert repopulse.github_full_name("https://github.com/Org/Repo/tree/main") == "org/repo"
    assert repopulse.github_full_name("not a url") == ""
