"""DigitalOcean tool module.

Each team's Coolify server is a DigitalOcean droplet. The token here is used to find
each team's droplet (the Coolify button on team cards) and, by superusers, to set up
new team servers (Set up server on a team's Coolify tab). This page lists the droplets
and which team each one belongs to. It only reads.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.dependencies import CurrentUser, require_user
from app.core.db import DbSession
from app.core.http import ExternalServiceError
from app.credentials.service import get_user_credential
from app.credentials.spec import CredentialScope, CredentialSpec
from app.modules.base import ToolModule, ToolStatus, status_for
from app.modules.digitalocean import client
from app.teams.models import Team

router = APIRouter(dependencies=[Depends(require_user)])


class DropletRead(BaseModel):
    id: str
    name: str
    ip: str | None
    region: str
    size: str
    status: str
    tags: list[str]
    # The workbench team whose card links this droplet, if any.
    team_id: int | None = None
    team_name: str | None = None


@router.get("/status", response_model=ToolStatus)
def status(user: CurrentUser, db: DbSession) -> ToolStatus:
    """Report whether the DigitalOcean integration is ready for the current user."""
    return status_for(module, db, user)


@router.get("/droplets", response_model=list[DropletRead])
def droplets(user: CurrentUser, db: DbSession, fresh: bool = False) -> list[DropletRead]:
    """Every droplet your token can see, with the team each one belongs to."""
    token = get_user_credential(db, user, "digitalocean_token")
    if token is None:
        raise HTTPException(status_code=400, detail="Add your DigitalOcean API token first.")
    try:
        found = client.list_droplets(token, fresh=fresh)
    except ExternalServiceError as err:
        raise HTTPException(status_code=502, detail=str(err)) from None
    # A team's Coolify link stores its droplet's id (and its IP in the label).
    owners: dict[str, Team] = {}
    for team in db.scalars(select(Team)):
        for link in team.links:
            if link.service_id == "coolify":
                if link.external_id:
                    owners[link.external_id] = team
                if "·" in link.label:
                    owners[link.label.rsplit("·", 1)[1].strip()] = team
    out = []
    for d in sorted(found, key=lambda d: d.name.lower()):
        owner = owners.get(d.id) or (owners.get(d.ip) if d.ip else None)
        out.append(
            DropletRead(
                id=d.id,
                name=d.name,
                ip=d.ip,
                region=d.region,
                size=d.size,
                status=d.status,
                tags=d.tags,
                team_id=owner.id if owner else None,
                team_name=owner.name if owner else None,
            )
        )
    return out


module = ToolModule(
    id="digitalocean",
    name="DigitalOcean",
    description="The course's droplets: each team's server, and new ones from Set up server.",
    router=router,
    credentials=[
        CredentialSpec(
            key="digitalocean_token",
            label="DigitalOcean API token",
            description=(
                "Finds each team's DigitalOcean droplet, the server its Coolify team deploys "
                "to (droplet:read is enough for that). To set up new team servers from the "
                "workbench it also needs droplet:create, ssh_key:read, and ssh_key:create."
            ),
            scope=CredentialScope.USER,
            help_url="https://cloud.digitalocean.com/account/api/tokens",
            placeholder="dop_v1_...",
        ),
    ],
)
