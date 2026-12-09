"""Tool checks: does each integration actually work right now, with the user's keys?

Each check only reads (or, for Coolify's MCP, just says hello). The results go on the
Report page and at the top of the course report.
"""

from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import http
from app.core.http import ExternalServiceError
from app.credentials.service import get_system_credential, get_user_credential
from app.teams.models import Team
from app.users.models import User

Outcome = Literal["ok", "problem", "not_set_up"]


class ToolCheck(BaseModel):
    tool: str
    outcome: Outcome
    detail: str


def _github(db: Session, user: User) -> ToolCheck:
    from app.modules.github import client
    from app.modules.github.module import org_name

    token = get_user_credential(db, user, "github_token")
    org = get_system_credential(db, "github_org")
    if token is None or org is None:
        return ToolCheck(tool="GitHub", outcome="not_set_up", detail="No token or organization.")
    repos = client.list_org_repos(token, org_name(org))
    private = sum(1 for r in repos if r.get("private"))
    if private == 0:
        return ToolCheck(
            tool="GitHub",
            outcome="problem",
            detail=f"Sees {len(repos)} repositories in {org_name(org)}, none private: the token "
            "can't read the teams' private project repos.",
        )
    return ToolCheck(
        tool="GitHub",
        outcome="ok",
        detail=f"Sees {len(repos)} repositories in {org_name(org)} ({private} private).",
    )


def _linear(db: Session, user: User) -> ToolCheck:
    from app.modules.linear import client

    key = get_user_credential(db, user, "linear_api_key")
    if key is None:
        return ToolCheck(tool="Linear", outcome="not_set_up", detail="No API key.")
    data = client._graphql(
        key, "{ organization { name } viewer { teams(first: 250) { nodes { id } } } }"
    )
    org = (data.get("organization") or {}).get("name", "?")
    mine = len(((data.get("viewer") or {}).get("teams") or {}).get("nodes") or [])
    linked = [
        x.external_id for t in db.scalars(select(Team)) for x in t.links if x.service_id == "linear"
    ]
    return ToolCheck(
        tool="Linear",
        outcome="ok",
        detail=f"Workspace {org}; you're in {mine} teams; {len(linked)} course teams linked.",
    )


def _coolify(db: Session) -> list[ToolCheck]:
    from app.modules.coolify.service import CoolifyError, client_for

    dashboard = get_system_credential(db, "coolify_url")
    if dashboard is None:
        return [ToolCheck(tool="Coolify", outcome="not_set_up", detail="No dashboard address.")]
    teams = list(db.scalars(select(Team).order_by(Team.name)))
    from app.modules.coolify.service import TOKEN_KEY
    from app.teams.credentials import get_team_credential

    connected, failed, client = 0, [], None
    # A team without a Coolify token just isn't connected yet (e.g. one added a moment
    # ago); only a token Coolify refuses, or Coolify being unreachable, is a problem.
    not_yet = [t.name for t in teams if get_team_credential(db, t.id, TOKEN_KEY) is None]
    for team in teams:
        if team.name in not_yet:
            continue
        try:
            c = client_for(db, team)
            c.team()
            connected += 1
            client = client or c
        except (CoolifyError, ExternalServiceError) as err:
            failed.append(f"{team.name}: {err}")
    waiting = f" Not connected yet: {', '.join(not_yet)}." if not_yet else ""
    if client is None:
        detail = failed[0] if failed else "No team is connected yet."
        outcome: Outcome = "problem" if failed else "not_set_up"
        return [ToolCheck(tool="Coolify API", outcome=outcome, detail=detail + waiting)]
    version = client.raw("GET", "/version")[1]
    api = ToolCheck(
        tool="Coolify API",
        outcome="ok" if not failed else "problem",
        detail=f"Version {version}; {connected} of {len(teams) - len(not_yet)} teams answer"
        + (f". {'; '.join(failed[:2])}" if failed else ".")
        + waiting,
    )
    # The MCP endpoint: a hello (initialize) only.
    hello = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "course-workbench", "version": "1"},
        },
    }
    try:
        answer = http.request_json(
            "POST",
            f"{client.base}/mcp",
            headers={
                "Authorization": f"Bearer {client._token}",
                "Accept": "application/json, text/event-stream",
            },
            body=hello,
            timeout=20,
        )
        ok = "serverInfo" in str(answer) or "protocolVersion" in str(answer)
        mcp = ToolCheck(
            tool="Coolify MCP",
            outcome="ok" if ok else "problem",
            detail="Answers at /mcp with a team token."
            if ok
            else f"Answered, but not like an MCP server: {str(answer)[:160]}",
        )
    except http.HttpError as err:
        mcp = ToolCheck(
            tool="Coolify MCP",
            outcome="problem",
            detail=f"/mcp answered {err.status}: {err.detail()[:160]}",
        )
    return [api, mcp]


def _digitalocean(db: Session, user: User) -> ToolCheck:
    from app.modules.digitalocean import client as digitalocean

    token = get_user_credential(db, user, "digitalocean_token")
    if token is None:
        return ToolCheck(tool="DigitalOcean", outcome="not_set_up", detail="No API token.")
    droplets = digitalocean.list_droplets(token, fresh=True)
    return ToolCheck(tool="DigitalOcean", outcome="ok", detail=f"Sees {len(droplets)} droplets.")


def _repopulse(db: Session, user: User) -> ToolCheck:
    from app.modules.repopulse.module import _client

    if get_user_credential(db, user, "repopulse_email") is None:
        return ToolCheck(tool="RepoPulse", outcome="not_set_up", detail="No RepoPulse login.")
    repos = _client(db, user).all_repos()
    return ToolCheck(
        tool="RepoPulse", outcome="ok", detail=f"Signed in; sees {len(repos)} repositories."
    )


def _dns(db: Session) -> ToolCheck:
    from app.modules.dns import client
    from app.modules.dns.module import _settings, is_configured

    if not is_configured(db):
        return ToolCheck(tool="DNS", outcome="not_set_up", detail="No DreamHost API key.")
    key, zone = _settings(db)
    return ToolCheck(
        tool="DNS", outcome="ok", detail=f"{len(client.list_records(key, zone))} records in {zone}."
    )


def run_checks(db: Session, user: User) -> list[ToolCheck]:
    """Every tool at once, each with its own database session (they can't be shared)."""
    from app.core.db import SessionLocal
    from app.core.parallel import settled

    checks: list[tuple[str, Any]] = [
        ("GitHub", lambda s, u: [_github(s, u)]),
        ("Linear", lambda s, u: [_linear(s, u)]),
        ("Coolify", lambda s, u: _coolify(s)),
        ("DigitalOcean", lambda s, u: [_digitalocean(s, u)]),
        ("RepoPulse", lambda s, u: [_repopulse(s, u)]),
        ("DNS", lambda s, u: [_dns(s)]),
    ]
    user_id = user.id

    def run(check: Any) -> list[ToolCheck]:
        with SessionLocal() as own:
            result: list[ToolCheck] = check(own, own.get(User, user_id))
            return result

    out: list[ToolCheck] = []
    for (name, _), result in zip(
        checks, settled(*[lambda c=c: run(c) for _, c in checks]), strict=True
    ):
        if isinstance(result, ExternalServiceError):
            out.append(ToolCheck(tool=name, outcome="problem", detail=str(result)))
        elif isinstance(result, Exception):
            raise result
        else:
            out += result
    return out
