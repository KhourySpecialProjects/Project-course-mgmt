"""RepoPulse tool module.

RepoPulse is the course's app for monitoring student repositories (health, contributor
analytics, commit quality, pull requests, notes). This module puts a RepoPulse button on
every team card that opens the team's page in RepoPulse:

- the RepoPulse page of one of the team's repositories (the one linked on its card, or
  one its Coolify apps deploy from), matched by GitHub URL; or else
- a RepoPulse collection named after the team.

It signs in to RepoPulse with the user's own RepoPulse login and only reads.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentUser, require_user
from app.core.db import DbSession
from app.core.http import ExternalServiceError
from app.core.naming import best_match
from app.credentials.service import get_system_credential, get_user_credential
from app.credentials.spec import CredentialScope, CredentialSpec
from app.modules.base import CreatedResource, TeamService, ToolModule, ToolStatus, status_for
from app.modules.repopulse import client
from app.teams.models import Team
from app.users.models import User

router = APIRouter(dependencies=[Depends(require_user)])


@router.get("/status", response_model=ToolStatus)
def status(user: CurrentUser, db: DbSession) -> ToolStatus:
    """Report whether the RepoPulse integration is ready for the current user."""
    return status_for(module, db, user)


def _client(db: Session, user: User) -> client.RepoPulseClient:
    url = get_system_credential(db, "repopulse_url")
    email = get_user_credential(db, user, "repopulse_email")
    password = get_user_credential(db, user, "repopulse_password")
    if url is None or email is None or password is None:
        raise ExternalServiceError("RepoPulse isn't set up yet.")
    return client.RepoPulseClient(url, email, password)


def find_by_name(db: Session, user: User, team_name: str) -> CreatedResource | None:
    """A RepoPulse collection, or else a repository, named after the team."""
    rp = _client(db, user)
    collections = rp.collections()
    collection = best_match(team_name, collections, names=lambda c: [c.name])
    if collection is not None:
        return CreatedResource(
            url=rp.collection_page(collection),
            external_id=f"collection:{collection.id}",
            label=f"RepoPulse · {collection.name}",
            already_existed=True,
        )
    repos = [r for c in collections for r in rp.repos(c.id)]
    repo = best_match(team_name, repos, names=lambda r: [r.name])
    if repo is None:
        return None
    return CreatedResource(
        url=rp.repo_page(repo),
        external_id=f"repo:{repo.id}",
        label=f"RepoPulse · {repo.name}",
        already_existed=True,
    )


def find_for_team(db: Session, user: User, team: Team) -> CreatedResource | None:
    """The RepoPulse page of one of the team's repositories, or else one named after it."""
    from app.modules.github.module import team_repos

    repos = team_repos(db, team)
    if repos:
        rp = _client(db, user)
        by_name = {client.github_full_name(r.github_url): r for r in rp.all_repos()}
        # Prefer a repository its Coolify apps deploy from (its project), then the linked one.
        for full in sorted(repos, key=lambda f: "Coolify" not in repos[f]):
            repo = by_name.get(full.lower())
            if repo is not None:
                return CreatedResource(
                    url=rp.repo_page(repo),
                    external_id=f"repo:{repo.id}",
                    label=f"RepoPulse · {repo.name}",
                    already_existed=True,
                )
    return find_by_name(db, user, team.name)


module = ToolModule(
    id="repopulse",
    name="RepoPulse",
    description="Repository health, contributor analytics, and pull-request tracking.",
    router=router,
    credentials=[
        CredentialSpec(
            key="repopulse_url",
            label="RepoPulse address",
            description="The course's RepoPulse, shared by everyone.",
            scope=CredentialScope.SYSTEM,
            placeholder="https://repopulse.cs4535.cloud",
        ),
        CredentialSpec(
            key="repopulse_email",
            label="RepoPulse email",
            description="The email you sign in to RepoPulse with.",
            scope=CredentialScope.USER,
            placeholder="you@northeastern.edu",
        ),
        CredentialSpec(
            key="repopulse_password",
            label="RepoPulse password",
            description=(
                "RepoPulse has no API keys, so the workbench signs in as you (read-only) to "
                "find each team's repository. Stored encrypted, like the other keys."
            ),
            scope=CredentialScope.USER,
        ),
    ],
    team_service=TeamService(
        resource_name="page",
        summary=(
            "Finds the team's repository in RepoPulse (the one linked on its card, or the "
            "one its Coolify apps deploy from), or a RepoPulse collection named after the "
            "team, and links it. Nothing in RepoPulse is changed."
        ),
        find=find_by_name,
        find_for_team=find_for_team,
    ),
)
