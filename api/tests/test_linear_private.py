"""Private Linear teams the user isn't in: found, linked, and joined (never created twice)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.teams import service as team_service
from tests.conftest import FakeHttp
from tests.test_teams import _create_team

LINEAR = "https://api.linear.app/graphql"
HIDDEN = {"id": "lin-dawn", "key": "DAWN", "name": "Before Dawn"}
SAMPLE = {"id": "lin-sam", "key": "SAM", "name": "Sample"}
ISSUE = {
    "identifier": "DAWN-1",
    "title": "Set up CI",
    "url": "https://linear.app/practicum/issue/DAWN-1",
    "updatedAt": "2026-11-29T10:00:00Z",
    "completedAt": None,
    "state": {"name": "In Progress", "type": "started"},
}


class Workspace:
    """A fake Linear workspace where Before Dawn is private and you start outside it."""

    def __init__(self, *, refuse_join: bool = False) -> None:
        self.refuse_join = refuse_join
        self.joins: list[dict[str, Any]] = []

    @property
    def member(self) -> bool:
        return bool(self.joins)

    def __call__(self, body: dict[str, Any]) -> dict[str, Any]:
        query = body["query"]
        mine = [{"id": SAMPLE["id"]}] + ([{"id": HIDDEN["id"]}] if self.member else [])
        if "teamCreate" in query:
            raise AssertionError("must not create a team that already exists")
        if "WorkbenchAllTeams" in query:
            states = [{"team": SAMPLE}] + [{"team": HIDDEN}] * 3
            return {"data": {"workflowStates": {"nodes": states, "pageInfo": {}}}}
        if "WorkbenchMembership" in query:
            team: dict[str, Any] | None = (
                {"private": True} if body["variables"]["id"] == HIDDEN["id"] else None
            )
            return {"data": {"viewer": {"teams": {"nodes": mine}}, "team": team}}
        if "WorkbenchViewer" in query:
            return {"data": {"viewer": {"id": "me"}}}
        if "WorkbenchJoinTeam" in query:
            if self.refuse_join:
                return {"errors": [{"message": "Forbidden"}]}
            self.joins.append(body["variables"])
            return {"data": {"teamMembershipCreate": {"success": True}}}
        if "WorkbenchTeamActivity" in query:
            issues = [ISSUE] if self.member else []
            team = {**HIDDEN, "private": True, "issues": {"nodes": issues}}
            return {"data": {"viewer": {"teams": {"nodes": mine}}, "team": team}}
        visible = [SAMPLE] + ([HIDDEN] if self.member else [])
        return {"data": {"organization": {"urlKey": "practicum"}, "teams": {"nodes": visible}}}


def _setup(staff: TestClient, fake_http: FakeHttp, **kwargs: Any) -> Workspace:
    staff.put("/api/credentials/me/linear_api_key", json={"value": "lin_api_secret_value"})
    workspace = Workspace(**kwargs)
    fake_http.on("POST", LINEAR, workspace)
    return workspace


def test_find_links_links_and_joins_a_private_team(staff: TestClient, fake_http: FakeHttp) -> None:
    workspace = _setup(staff, fake_http)
    team = _create_team(staff, "Before Dawn")

    r = staff.post(f"/api/teams/{team['id']}/connect")
    assert r.status_code == 200, r.text
    result = next(x for x in r.json()["results"] if x["service_id"] == "linear")
    assert result["outcome"] == "linked"
    assert "Joined it in Linear" in result["message"]
    assert workspace.joins == [{"team": "lin-dawn", "user": "me"}]
    link = next(x for x in r.json()["team"]["links"] if x["service_id"] == "linear")
    assert link["url"] == "https://linear.app/practicum/team/DAWN"

    updates = staff.get(f"/api/tools/linear/teams/{team['id']}/updates").json()
    assert updates["error"] is None
    assert [i["identifier"] for i in updates["issues"]] == ["DAWN-1"]


def test_card_button_links_instead_of_creating_and_joins(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    workspace = _setup(staff, fake_http)
    team = _create_team(staff, "Before Dawn")
    r = staff.post(f"/api/teams/{team['id']}/services/linear")
    assert r.status_code == 200, r.text
    link = next(x for x in r.json()["team"]["links"] if x["service_id"] == "linear")
    assert link["label"] == "Before Dawn (DAWN)"
    assert workspace.member


def test_add_team_form_joins_on_save_but_never_while_typing(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    workspace = _setup(staff, fake_http)
    services = staff.get("/api/teams/lookup", params={"name": "Before Dawn"}).json()["services"]
    found = next(s for s in services if s["service_id"] == "linear")["found"]
    assert found["url"] == "https://linear.app/practicum/team/DAWN"
    assert not workspace.member  # looking changes nothing

    link = {"service_id": "linear", **found}
    r = staff.post("/api/teams", json={"name": "Before Dawn", "links": [link]})
    assert r.status_code == 201, r.text
    assert workspace.member


def test_a_refused_join_keeps_the_link_and_offers_the_button(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    _setup(staff, fake_http, refuse_join=True)
    team = _create_team(staff, "Before Dawn")

    r = staff.post(f"/api/teams/{team['id']}/connect")
    result = next(x for x in r.json()["results"] if x["service_id"] == "linear")
    assert result == {
        "service_id": "linear",
        "outcome": "linked",
        "message": "Linked Before Dawn (DAWN).",
    }

    updates = staff.get(f"/api/tools/linear/teams/{team['id']}/updates").json()
    assert "Before Dawn is a private Linear team and you're not a member" in updates["error"]
    assert updates["can_join"] is True
    r = staff.post(f"/api/tools/linear/teams/{team['id']}/join")
    assert r.status_code == 502
    assert r.json()["detail"].startswith("Linear error: Forbidden. To join a private team")


def test_join_button(staff: TestClient, fake_http: FakeHttp) -> None:
    workspace = _setup(staff, fake_http)
    team = _create_team(staff, "Before Dawn")
    # A link pasted by hand, without the team's id, isn't joined automatically.
    r = staff.post(
        f"/api/teams/{team['id']}/links",
        json={"service_id": "linear", "url": "https://linear.app/practicum/team/DAWN"},
    )
    assert r.status_code == 201, r.text
    assert not workspace.member
    assert staff.get(f"/api/tools/linear/teams/{team['id']}/updates").json()["can_join"] is True

    r = staff.post(f"/api/tools/linear/teams/{team['id']}/join")
    assert r.status_code == 200, r.text
    assert workspace.joins == [{"team": "lin-dawn", "user": "me"}]
    assert r.json()["can_join"] is False
    assert [i["identifier"] for i in r.json()["issues"]] == ["DAWN-1"]


def test_dashboard_sync_links_new_things_and_joins_linked_teams(
    staff: TestClient, fake_http: FakeHttp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(team_service, "_last_sync", {})
    workspace = _setup(staff, fake_http, refuse_join=True)
    # Linked while joining wasn't possible (like the course's first teams).
    dawn = _create_team(staff, "Before Dawn")
    staff.post(f"/api/teams/{dawn['id']}/connect")
    assert not workspace.member

    workspace.refuse_join = False
    r = staff.post("/api/teams/sync")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ran"] is True
    assert body["changes"] == [
        "Before Dawn: Before Dawn (DAWN). Joined it in Linear, since it's private, so its "
        "issues show here."
    ]
    assert workspace.joins == [{"team": "lin-dawn", "user": "me"}]

    # Opening the dashboard again soon after doesn't check everything again.
    again = staff.post("/api/teams/sync").json()
    assert again == {"ran": False, "changes": [], "teams": []}


def test_dashboard_sync_links_a_team_made_later(
    staff: TestClient, fake_http: FakeHttp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(team_service, "_last_sync", {})
    workspace = _setup(staff, fake_http)
    _create_team(staff, "Before Dawn")  # no Linear link yet

    body = staff.post("/api/teams/sync").json()
    assert body["changes"] == [
        "Before Dawn: Linked Before Dawn (DAWN). Joined it in Linear, since it's private, so "
        "its issues show here."
    ]
    assert workspace.member
    links = body["teams"][0]["links"]
    assert [x["url"] for x in links] == ["https://linear.app/practicum/team/DAWN"]
