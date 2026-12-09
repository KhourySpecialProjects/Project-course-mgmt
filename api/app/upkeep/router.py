"""Endpoints under /api/upkeep: the weekly schedule, running it now, and the results."""

import json
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.auth.dependencies import CurrentSuperuser, require_user
from app.core.db import DbSession
from app.upkeep import service
from app.upkeep.models import UpkeepRun

router = APIRouter(prefix="/upkeep", tags=["upkeep"], dependencies=[Depends(require_user)])


class UpkeepWrite(BaseModel):
    enabled: bool
    weekday: int = Field(ge=0, le=6)
    hour: int = Field(ge=0, le=23)
    timezone: str = "America/New_York"
    install_security_updates: bool = False
    docker_cleanup: bool = False

    @field_validator("timezone")
    @classmethod
    def _check_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown time zone {v!r}") from None
        return v


class RunBrief(BaseModel):
    id: int
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None


class RunRead(RunBrief):
    summary: dict[str, Any]


class UpkeepRead(UpkeepWrite):
    next_run_at: datetime | None
    run_as: str | None
    runs: list[RunBrief]


def _brief(r: UpkeepRun) -> RunBrief:
    return RunBrief(
        id=r.id,
        trigger=r.trigger,
        status=r.status,
        started_at=r.started_at,
        finished_at=r.finished_at,
    )


def _read(r: UpkeepRun) -> RunRead:
    try:
        summary = json.loads(r.summary) if r.summary else {}
    except ValueError:
        summary = {}
    return RunRead(**_brief(r).model_dump(), summary=summary if isinstance(summary, dict) else {})


@router.get("", response_model=UpkeepRead)
def get_upkeep(db: DbSession) -> UpkeepRead:
    s = service.get_settings(db)
    runs = db.scalars(select(UpkeepRun).order_by(UpkeepRun.id.desc()).limit(8))
    from app.users.models import User

    run_as = db.get(User, s.run_as_id) if s.run_as_id else None
    return UpkeepRead(
        enabled=s.enabled,
        weekday=s.weekday,
        hour=s.hour,
        timezone=s.timezone,
        install_security_updates=s.install_security_updates,
        docker_cleanup=s.docker_cleanup,
        next_run_at=s.next_run_at if s.enabled else None,
        run_as=(run_as.full_name or run_as.email) if run_as else None,
        runs=[_brief(r) for r in runs],
    )


@router.put("", response_model=UpkeepRead)
def set_upkeep(body: UpkeepWrite, user: CurrentSuperuser, db: DbSession) -> UpkeepRead:
    """Turn the weekly run on or off and set what it does (superusers). It runs with your
    GitHub and Linear keys."""
    s = service.get_settings(db)
    for field, value in body.model_dump().items():
        setattr(s, field, value)
    s.run_as_id = user.id
    s.next_run_at = service.next_slot(s, datetime.now(UTC)) if body.enabled else None
    db.commit()
    return get_upkeep(db)


@router.post("/run", response_model=RunBrief, status_code=202)
def run_now(background: BackgroundTasks, user: CurrentSuperuser, db: DbSession) -> RunBrief:
    """Run the checks now (superusers), whether or not the schedule is on."""
    s = service.get_settings(db)
    if s.run_as_id is None:
        s.run_as_id = user.id
    running = db.scalar(select(UpkeepRun).where(UpkeepRun.status == "running"))
    if running is not None and (datetime.now(UTC) - running.started_at).total_seconds() < 3 * 3600:
        raise HTTPException(status_code=409, detail="Upkeep is already running.")
    run = UpkeepRun(trigger=user.full_name or user.email)
    db.add(run)
    db.commit()
    background.add_task(service.execute, run.id)
    return _brief(run)


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(run_id: int, db: DbSession) -> RunRead:
    run = db.get(UpkeepRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return _read(run)


@router.get("/latest", response_model=RunRead | None)
def latest(db: DbSession) -> RunRead | None:
    """The last finished run (for Needs attention and the report)."""
    run = db.scalar(
        select(UpkeepRun).where(UpkeepRun.status != "running").order_by(UpkeepRun.id.desc())
    )
    return _read(run) if run else None
