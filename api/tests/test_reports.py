"""Tool checks and the course report."""

from fastapi.testclient import TestClient

from tests.conftest import FakeHttp
from tests.test_teams import _create_team


def test_checks_say_what_isnt_set_up(staff: TestClient) -> None:
    r = staff.get("/api/reports/checks")
    assert r.status_code == 200, r.text
    outcomes = {c["tool"]: c["outcome"] for c in r.json()}
    assert outcomes == {
        "GitHub": "not_set_up",
        "Linear": "not_set_up",
        "Coolify": "not_set_up",
        "DigitalOcean": "not_set_up",
        "RepoPulse": "not_set_up",
        "DNS": "not_set_up",
    }


def test_course_report_lists_every_team(staff: TestClient) -> None:
    team = _create_team(staff, "Before Dawn")
    staff.post(f"/api/teams/{team['id']}/members", json={"name": "Alison Ye"})
    r = staff.get("/api/reports/course")
    assert r.status_code == 200, r.text
    md = r.json()["markdown"]
    assert md.startswith("# Course Workbench report")
    assert "## Tool checks" in md
    assert "### Before Dawn" in md
    assert "**Students:** Alison Ye" in md
    assert "Hasn't run yet" in md


def test_a_team_not_yet_on_coolify_isnt_a_coolify_problem(
    staff: TestClient, fake_http: FakeHttp
) -> None:
    from tests.test_coolify_panel import _fake_coolify, _setup

    _setup(staff)  # a connected team
    _fake_coolify(fake_http)
    fake_http.on("GET", "https://coolify.test/api/v1/version", "4.7.10")
    fake_http.on(
        "POST", "https://coolify.test/mcp", {"result": {"serverInfo": {"name": "coolify"}}}
    )
    _create_team(staff, "Brand New")  # just added, no Coolify yet
    checks = {c["tool"]: c for c in staff.get("/api/reports/checks").json()}
    assert checks["Coolify API"]["outcome"] == "ok", checks["Coolify API"]
    assert "Not connected yet: Brand New." in checks["Coolify API"]["detail"]
