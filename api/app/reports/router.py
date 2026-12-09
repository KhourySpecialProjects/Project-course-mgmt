"""Endpoints under /api/reports: tool checks, and the course report as Markdown."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentUser, require_user
from app.core.db import DbSession
from app.reports.checks import ToolCheck, run_checks
from app.teams.models import Team
from app.upkeep.models import UpkeepRun
from app.users.models import User

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(require_user)])

MARK = {"ok": "✅", "problem": "⚠️", "not_set_up": "—"}


def app_health(status: str) -> str:
    """Same rules as the dashboard (web/src/modules/coolify/health.ts)."""
    state, _, rest = status.partition(":")
    health, _, extra = rest.partition(":")
    if extra == "excluded" or not state:
        return "ignore"
    if state == "running":
        return "warn" if health == "unhealthy" else "ok"
    return "down" if state in ("exited", "stopped", "restarting", "degraded") else "warn"


class CourseReport(BaseModel):
    generated_at: datetime
    checks: list[ToolCheck]
    markdown: str


@router.get("/checks", response_model=list[ToolCheck])
def tool_checks(user: CurrentUser, db: DbSession) -> list[ToolCheck]:
    """Does each integration work right now, with your keys? Only reads."""
    return run_checks(db, user)


def _team_section(
    db: Session, user: User, team: Team, summary: Any, upkeep: dict[str, Any] | None
) -> list[str]:
    from app.modules.github.module import team_updates as github_updates
    from app.modules.linear.module import team_updates as linear_updates

    lines = [f"### {team.name}", ""]
    if team.members:
        lines.append("**Students:** " + ", ".join(m.name for m in team.members))
    links = {x.service_id: x for x in team.links if x.service_id}
    if links.get("github"):
        lines.append(f"**Repository:** [{links['github'].label}]({links['github'].url})")
    if links.get("linear"):
        lines.append(f"**Linear:** [{links['linear'].label}]({links['linear'].url})")
    if summary is not None:
        if summary.error:
            lines.append(f"**Coolify:** couldn't be read ({summary.error})")
        elif summary.connected:
            apps = [a for a in summary.apps if app_health(a.status) != "ignore"]
            up = sum(1 for a in apps if app_health(a.status) == "ok")
            down = [a.name for a in apps if app_health(a.status) == "down"]
            line = f"**Coolify:** {up}/{len(apps)} running"
            if down:
                line += f"; stopped: {', '.join(down)}"
            urgent = [
                a.name
                for a in summary.apps
                if a.security and (a.security.status == "update_now" or a.security.exploited_count)
            ]
            if urgent:
                line += f"; urgent security updates: {', '.join(urgent)}"
            lines.append(line)
            for s in summary.servers:
                bits = []
                if s.security_count:
                    bits.append(f"{s.security_count} security updates waiting")
                if s.reboot_required:
                    bits.append("needs a reboot")
                if s.reachable is False:
                    bits.append("not reachable")
                lines.append(f"**Server {s.name}** ({s.ip}): {', '.join(bits) or 'up to date'}")
    try:
        repos = github_updates(db, user, team)
    except Exception:
        repos = []
    week = datetime.now(UTC) - timedelta(days=7)
    for r in repos:
        if r.error:
            lines.append(f"**GitHub {r.full_name}:** {r.error}")
            continue
        last = r.commits[0] if r.commits else None
        merged = sum(
            1 for p in r.recent_merged if p.updated_at and p.updated_at >= week.isoformat()
        )
        lines.append(
            f"**GitHub {r.full_name}:** last commit "
            + (f"{last.date[:10]} by {last.author}" if last else "none")
            + f"; {len(r.open_pulls)} open PRs; {merged} merged this week"
        )
    try:
        lin = linear_updates(db, user, team)
    except Exception:
        lin = None
    if lin is not None and not lin.error:
        done = sum(1 for i in lin.issues if i.completed_at and i.completed_at >= week.isoformat())
        lines.append(
            f"**Linear:** {done} done this week, {lin.counts.get('started', 0)} in progress, "
            f"{sum(lin.counts.get(k, 0) for k in ('unstarted', 'backlog', 'triage'))} to do"
        )
    elif lin is not None and lin.error:
        lines.append(f"**Linear:** {lin.error}")
    if upkeep:
        for f in upkeep.get("backups", []) + upkeep.get("access", []):
            if f.get("level") in ("red", "orange"):
                lines.append(f"- {f['text']}")
    return [
        *(line if line.startswith(("###", "- ")) or not line else f"{line}  " for line in lines),
        "",
    ]


@router.get("/course", response_model=CourseReport)
def course_report(user: CurrentUser, db: DbSession) -> CourseReport:
    """The whole course in one Markdown write-up: tool checks, what needs attention,
    weekly upkeep, and every team's state and recent work. Only reads."""
    from app.modules.coolify.service import course_summary

    now = datetime.now(UTC)
    teams = list(db.scalars(select(Team).order_by(Team.name)))
    checks = run_checks(db, user)
    summary = course_summary(db, teams)
    by_team = {t.team_id: t for t in summary.teams}
    run = db.scalar(
        select(UpkeepRun).where(UpkeepRun.status != "running").order_by(UpkeepRun.id.desc())
    )
    upkeep: dict[int, dict[str, Any]] = {}
    if run and run.summary:
        try:
            upkeep = {t["team_id"]: t for t in json.loads(run.summary).get("teams", [])}
        except (ValueError, KeyError, TypeError):
            upkeep = {}

    md = [
        "# Course Workbench report",
        "",
        f"Generated {now:%A %B %d, %Y at %H:%M} UTC by {user.full_name or user.email}.",
        "",
        "## Tool checks",
        "",
        "| Tool | | Details |",
        "| --- | --- | --- |",
        *[f"| {c.tool} | {MARK[c.outcome]} | {c.detail.replace('|', '/')} |" for c in checks],
        "",
        "## Weekly upkeep",
        "",
    ]
    if run:
        md.append(
            f"Last run {run.started_at:%b %d %H:%M} UTC ({run.trigger}), {run.status}. "
            "Backup and access findings are listed under each team."
        )
    else:
        md.append("Hasn't run yet (turn it on in the Security page).")
    md += ["", "## Teams", ""]
    for team in teams:
        md += _team_section(db, user, team, by_team.get(team.id), upkeep.get(team.id))
    return CourseReport(generated_at=now, checks=checks, markdown="\n".join(md))
