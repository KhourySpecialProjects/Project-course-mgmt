"""Weekly upkeep: what a run checks, when the next one is, and the scheduler.

A run goes through every team connected to Coolify:

- **Servers:** a system-update check (or installing security updates, if turned on),
  and Coolify's Docker cleanup (if turned on).
- **Backups:** every database should have a scheduled backup whose last run worked
  and is recent.
- **Access:** people in the team's Coolify team, Linear team, or (as outside
  collaborators) its GitHub repository who aren't on its roster and aren't staff.

The results feed the dashboard's Needs attention and the course report. The scheduler
is a background thread in the API; a database update claims each run, so only one of
several API processes ever runs it.
"""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.http import ExternalServiceError
from app.credentials.service import get_user_credential
from app.teams.models import Team
from app.upkeep.models import UpkeepRun, UpkeepSettings
from app.users.models import User

logger = logging.getLogger(__name__)
CHECK_EVERY_SECONDS = 300
BACKUP_MAX_AGE = timedelta(days=8)


def get_settings(db: Session) -> UpkeepSettings:
    settings = db.get(UpkeepSettings, 1)
    if settings is None:
        settings = UpkeepSettings(id=1)
        db.add(settings)
        db.commit()
    return settings


def next_slot(settings: UpkeepSettings, after: datetime) -> datetime:
    """The next ``weekday`` at ``hour`` (in the settings' timezone) after ``after``."""
    tz = ZoneInfo(settings.timezone or "America/New_York")
    local = after.astimezone(tz)
    candidate = local.replace(hour=settings.hour, minute=0, second=0, microsecond=0)
    candidate += timedelta(days=(settings.weekday - candidate.weekday()) % 7)
    while candidate <= local:
        candidate += timedelta(days=7)
    return candidate.astimezone(UTC)


# --- one run ------------------------------------------------------------------------------


def _items(data: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        data = data.get(key) or data.get("data") or []
    return [x for x in data or [] if isinstance(x, dict)]


def _when(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _servers(
    db: Session, team: Team, user: User, settings: UpkeepSettings, client: Any
) -> list[dict[str, Any]]:
    from app.modules.coolify import service as coolify
    from app.modules.coolify.models import ServerJob

    out = []
    kind = "patch_security" if settings.install_security_updates else "patch_check"
    for server in client.servers():
        uuid, name = str(server.get("uuid")), str(server.get("name") or "")
        row: dict[str, Any] = {"name": name, "uuid": uuid}
        try:
            job = coolify.start_job(db, team, uuid, kind, user)
            coolify.run_job(job.id)
            db.expire_all()
            done = db.get(ServerJob, job.id)
            result = json.loads(done.result) if done and done.result else {}
            row.update(
                updates=result.get("update_count", 0),
                security=result.get("security_count", 0),
                reboot=bool(result.get("reboot_required")),
                installed=kind == "patch_security"
                and done is not None
                and done.status == "succeeded",
                error=done.error if done else "",
            )
        except (coolify.CoolifyError, ExternalServiceError) as err:
            row["error"] = str(err)
        if settings.docker_cleanup:
            try:
                client.docker_cleanup(uuid)
                row["cleaned"] = True
            except ExternalServiceError as err:
                row["cleanup_error"] = str(err)
        out.append(row)
    return out


def _backups(client: Any, now: datetime) -> list[dict[str, Any]]:
    findings = []
    for database in client.resources("databases"):
        uuid, name = str(database.get("uuid")), str(database.get("name") or "database")
        status_code, data = client.raw("GET", f"/databases/{uuid}/backups")
        backups = _items(data, "backups") if status_code == 200 else []
        if not backups:
            findings.append({"level": "orange", "text": f"{name} has no scheduled backups"})
            continue
        for backup in backups:
            status_code, data = client.raw(
                "GET", f"/databases/{uuid}/backups/{backup.get('uuid')}/executions"
            )
            runs = _items(data, "executions") if status_code == 200 else []
            runs.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
            latest = runs[0] if runs else None
            when = _when(latest.get("created_at")) if latest else None
            if latest is None:
                findings.append({"level": "orange", "text": f"{name}'s backup has never run"})
            elif str(latest.get("status")) not in ("success", "succeeded", "completed"):
                findings.append({"level": "red", "text": f"{name}'s last backup failed"})
            elif when and now - when > BACKUP_MAX_AGE:
                days = (now - when).days
                findings.append(
                    {"level": "orange", "text": f"{name}'s last backup was {days} days ago"}
                )
            else:
                findings.append(
                    {
                        "level": "ok",
                        "text": f"{name} backed up {when:%b %d}" if when else f"{name} backed up",
                    }
                )
    return findings


def _access(
    db: Session, team: Team, user: User, coolify_members: list[dict[str, Any]], staff: set[str]
) -> list[dict[str, Any]]:
    from app.modules.coolify.service import deployed_repos
    from app.modules.github import client as github
    from app.modules.linear import client as linear

    emails = {m.email.lower() for m in team.members if m.email} | staff
    logins = {m.github_username.lower() for m in team.members if m.github_username}
    findings = []
    for m in coolify_members:
        email = str(m.get("email") or "").lower()
        if email and email not in emails:
            findings.append(
                {
                    "level": "orange",
                    "text": f"Coolify: {m.get('name') or email} ({email}) isn't on the roster",
                }
            )
    link = next((x for x in team.links if x.service_id == "linear"), None)
    key = get_user_credential(db, user, "linear_api_key")
    if link and link.external_id and key:
        try:
            for m in linear.team_members(key, link.external_id):
                email = str(m.get("email") or "").lower()
                if not m.get("admin") and email and email not in emails:
                    findings.append(
                        {
                            "level": "orange",
                            "text": f"Linear: {m.get('name') or email} isn't on the roster",
                        }
                    )
        except ExternalServiceError as err:
            findings.append({"level": "gray", "text": f"Linear couldn't be checked: {err}"})
    token = get_user_credential(db, user, "github_token")
    if token:
        for full in list(deployed_repos(db, team))[:2]:
            try:
                outside = github._get(
                    token, f"/repos/{full}/collaborators?affiliation=outside&per_page=100"
                )
            except ExternalServiceError as err:
                findings.append(
                    {"level": "gray", "text": f"GitHub {full} couldn't be checked: {err}"}
                )
                continue
            for c in outside or []:
                login = str(c.get("login") or "")
                if login and login.lower() not in logins:
                    findings.append(
                        {
                            "level": "orange",
                            "text": f"GitHub: outside collaborator {login} on {full} "
                            "isn't on the roster",
                        }
                    )
    return findings


def run_checks(db: Session, settings: UpkeepSettings) -> dict[str, Any]:
    from app.modules.coolify.service import CoolifyError, client_for

    user = db.get(User, settings.run_as_id) if settings.run_as_id else None
    if user is None:
        raise RuntimeError("Nobody to run as: turn weekly upkeep on again in the Security page.")
    now = datetime.now(UTC)
    staff = {u.email.lower() for u in db.scalars(select(User)) if u.email}
    teams = list(db.scalars(select(Team).order_by(Team.name)))
    clients: dict[int, Any] = {}
    members: dict[int, list[dict[str, Any]]] = {}
    seen: dict[str, int] = {}
    for team in teams:
        try:
            client = client_for(db, team)
            status_code, data = client.raw("GET", "/teams/current/members")
        except (CoolifyError, ExternalServiceError):
            continue
        clients[team.id] = client
        members[team.id] = data if status_code == 200 and isinstance(data, list) else []
        for m in members[team.id]:
            if m.get("email"):
                seen[str(m["email"]).lower()] = seen.get(str(m["email"]).lower(), 0) + 1
    # Professors and TAs are in (nearly) every team's Coolify; students are in one.
    if len(clients) >= 3:
        staff |= {e for e, n in seen.items() if n >= max(3, (len(clients) + 1) // 2)}

    out = []
    for team in teams:
        row: dict[str, Any] = {
            "team_id": team.id,
            "team_name": team.name,
            "servers": [],
            "backups": [],
            "access": [],
            "errors": [],
        }
        team_client = clients.get(team.id)
        if team_client is None:
            row["errors"].append("Not connected to Coolify")
            out.append(row)
            continue
        try:
            row["servers"] = _servers(db, team, user, settings, team_client)
        except (CoolifyError, ExternalServiceError) as err:
            row["errors"].append(f"Servers: {err}")
        try:
            row["backups"] = _backups(team_client, now)
        except (CoolifyError, ExternalServiceError) as err:
            row["errors"].append(f"Backups: {err}")
        try:
            row["access"] = _access(db, team, user, members.get(team.id, []), staff)
        except (CoolifyError, ExternalServiceError) as err:
            row["errors"].append(f"Access: {err}")
        out.append(row)
    return {"teams": out}


def execute(run_id: int) -> None:
    """Do the run (in the background or the scheduler thread)."""
    with SessionLocal() as db:
        run = db.get(UpkeepRun, run_id)
        if run is None:
            return
        try:
            run.summary = json.dumps(run_checks(db, get_settings(db)))
            run.status = "succeeded"
        except Exception as err:
            logger.exception("Upkeep run %s failed", run_id)
            run.summary = json.dumps({"error": str(err), "teams": []})
            run.status = "failed"
        run.finished_at = datetime.now(UTC)
        db.commit()


# --- the schedule ---------------------------------------------------------------------


def claim_due_run(now: datetime | None = None) -> int | None:
    """If the weekly run is due, claim it (only one process wins) and return its id."""
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        settings = db.get(UpkeepSettings, 1)
        if settings is None or not settings.enabled or settings.next_run_at is None:
            return None
        due = settings.next_run_at
        if due > now:
            return None
        claimed = db.execute(
            update(UpkeepSettings)
            .where(UpkeepSettings.id == 1, UpkeepSettings.next_run_at == due)
            .values(next_run_at=next_slot(settings, now))
        )
        if claimed.rowcount != 1:  # type: ignore[attr-defined]
            db.rollback()
            return None
        run = UpkeepRun(trigger="schedule")
        db.add(run)
        db.commit()
        return run.id


_stop = threading.Event()


def _loop() -> None:
    while not _stop.wait(CHECK_EVERY_SECONDS):
        try:
            run_id = claim_due_run()
            if run_id is not None:
                execute(run_id)
        except Exception:
            logger.exception("Upkeep scheduler error")


def start_scheduler() -> None:
    _stop.clear()
    threading.Thread(target=_loop, name="upkeep-scheduler", daemon=True).start()


def stop_scheduler() -> None:
    _stop.set()
