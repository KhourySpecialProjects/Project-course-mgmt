"""Weekly upkeep: the schedule, claiming a due run once, and what a run finds."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.modules.coolify import ssh
from app.upkeep import service
from app.upkeep.models import UpkeepSettings
from tests.conftest import FakeHttp
from tests.test_coolify_panel import APT_LIST, KEY, FakeShell, _fake_coolify, _setup

C = "https://coolify.test/api/v1"


def test_next_slot_is_the_next_weekday_at_the_hour_in_the_timezone() -> None:
    s = UpkeepSettings(weekday=0, hour=6, timezone="America/New_York")
    # Sunday Nov 29 2026, 12:00 UTC -> Monday Nov 30, 06:00 New York (11:00 UTC).
    after = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    assert service.next_slot(s, after) == datetime(2026, 11, 30, 11, 0, tzinfo=UTC)
    # Right at that moment: the following week.
    assert service.next_slot(s, datetime(2026, 11, 30, 11, 0, tzinfo=UTC)) == datetime(
        2026, 12, 7, 11, 0, tzinfo=UTC
    )


def test_turning_it_on_needs_a_superuser_and_sets_the_next_run(
    staff: TestClient, client: TestClient
) -> None:
    r = staff.put(
        "/api/upkeep",
        json={"enabled": True, "weekday": 0, "hour": 6, "timezone": "America/New_York"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True
    assert body["install_security_updates"] is False  # off unless asked for
    assert body["next_run_at"] is not None
    assert body["run_as"] is not None
    bad = staff.put(
        "/api/upkeep", json={"enabled": True, "weekday": 0, "hour": 6, "timezone": "Mars/Base"}
    )
    assert bad.status_code == 422


def test_a_due_run_is_claimed_only_once(db: Session) -> None:
    s = service.get_settings(db)
    s.enabled = True
    s.next_run_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    first = service.claim_due_run()
    second = service.claim_due_run()
    assert first is not None
    assert second is None
    db.refresh(s)
    assert s.next_run_at is not None and s.next_run_at > datetime.now(UTC)


def test_a_run_checks_servers_backups_and_access(
    staff: TestClient, fake_http: FakeHttp, monkeypatch: pytest.MonkeyPatch
) -> None:
    team = _setup(staff)
    _fake_coolify(fake_http)
    fake_http.on("GET", f"{C}/security/keys", [{"uuid": "k1", "private_key": KEY}])
    fake_http.on(
        "GET",
        f"{C}/teams/current/members",
        [
            {"name": "stranger", "email": "someone@else.org"},
            {"name": "Staff", "email": "staff@example.com"},
        ],
    )
    fake_http.on("GET", f"{C}/databases/db1/backups", [])
    shell = FakeShell(
        {
            "command -v apt-get": (0, "/usr/bin/apt-get"),
            "apt list --upgradable": (0, APT_LIST),
            "reboot-required": (0, ""),
        }
    )
    monkeypatch.setattr(ssh, "connect", lambda target: shell)

    r = staff.post("/api/upkeep/run")
    assert r.status_code == 202, r.text
    run = staff.get(f"/api/upkeep/runs/{r.json()['id']}").json()
    assert run["status"] == "succeeded", run
    [row] = run["summary"]["teams"]
    assert row["team_id"] == team["id"]
    [server] = row["servers"]
    assert (server["updates"], server["security"], server["installed"]) == (3, 2, False)
    assert row["backups"] == [{"level": "orange", "text": "postgres has no scheduled backups"}]
    assert row["access"] == [
        {"level": "orange", "text": "Coolify: stranger (someone@else.org) isn't on the roster"}
    ]
    # Only a check: nothing was installed.
    assert not any("apt-get" in c and "upgrade" in c and "-y" in c for c in shell.commands)
    latest = staff.get("/api/upkeep/latest").json()
    assert latest["id"] == run["id"]
