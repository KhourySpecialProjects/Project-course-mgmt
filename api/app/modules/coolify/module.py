"""Coolify tool module.

The course runs one Coolify dashboard (an administrator sets its address in
System settings). Each student team is its own Team in Coolify, with its own
DigitalOcean droplet added as that team's server.

Two ways in:

- The team card's Coolify button. With your DigitalOcean token, the workbench
  finds the team's droplet (named or tagged after the team) and links Coolify,
  noting which server is theirs (``team_service`` below).
- The team's Coolify panel (``/teams/<id>/coolify`` in the web app), which works
  with the team's own Coolify API token (Coolify tokens only see their own team):
  servers, apps, deploy/restart/stop, logs, deployments, environment variables,
  security scan results, Docker cleanup, and, over SSH with Coolify's key for the
  server, patch checks, patching, and on-demand image scans. The course-wide
  Security page (``GET /security``) puts every team's results side by side.

Endpoints are under /api/tools/coolify; see service.py for what each does.
"""

from collections.abc import Callable
from typing import Annotated, NoReturn
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentSuperuser, CurrentUser, require_user
from app.core.db import DbSession
from app.core.http import ExternalServiceError
from app.core.naming import best_match
from app.credentials.service import get_system_credential, get_user_credential
from app.credentials.spec import CredentialScope, CredentialSpec
from app.modules.base import CreatedResource, TeamService, ToolModule, ToolStatus, status_for
from app.modules.coolify import apps, proxy, servers, service
from app.modules.coolify.client import MissingPermissionError, is_missing_permission
from app.modules.coolify.schemas import (
    ActionResult,
    ApiRequest,
    ApiResponse,
    AutoConnectResult,
    CourseSummary,
    Deployment,
    DeploymentDetail,
    EnvVar,
    EnvWrite,
    ImageScanningUpdate,
    JobRead,
    JobStart,
    Logs,
    PanelOverview,
    ResourceAction,
    ResourceFindings,
    ResourceKind,
    TeamSecurity,
)
from app.modules.coolify.service import CoolifyError
from app.modules.digitalocean import client as digitalocean
from app.teams.models import Team
from app.teams.service import TeamError, get_team, list_teams
from app.users.models import User

router = APIRouter(dependencies=[Depends(require_user)])


@router.get("/status", response_model=ToolStatus)
def status_(user: CurrentUser, db: DbSession) -> ToolStatus:
    """Report whether the Coolify integration is ready for the current user."""
    return status_for(module, db, user)


def dashboard_url(saved: str) -> str:
    """Tidy the saved dashboard address: "coolify.example.edu/" -> "https://coolify.example.edu"."""
    url = saved.strip().rstrip("/")
    if not urlsplit(url).scheme:
        url = f"https://{url}"
    return url


def find_team_server(db: Session, user: User, team_name: str) -> CreatedResource | None:
    """The team's droplet, linked to the Coolify dashboard; None if no droplet matches."""
    dashboard = get_system_credential(db, "coolify_url")
    token = get_user_credential(db, user, "digitalocean_token")
    if dashboard is None:
        raise ExternalServiceError("Coolify isn't set up yet.")
    if token is None:
        raise ExternalServiceError(
            "Add your DigitalOcean API token (Tools → DigitalOcean) so the workbench can find "
            "the team's server."
        )
    droplets = digitalocean.list_droplets(token)
    droplet = best_match(team_name, droplets, names=lambda d: [d.name, *d.tags])
    if droplet is None:
        return None
    return CreatedResource(
        url=dashboard_url(dashboard),
        external_id=droplet.id,
        label=f"{droplet.name} · {droplet.ip or 'no IP address yet'}",
        already_existed=True,
    )


# --- the team panel ---------------------------------------------------------------


def _raise(err: CoolifyError | ExternalServiceError | TeamError) -> NoReturn:
    if isinstance(err, ExternalServiceError):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(err))
    raise HTTPException(err.status_code, detail=err.message)


def _team(db: Session, team_id: int) -> Team:
    try:
        return get_team(db, team_id)
    except TeamError as err:
        _raise(err)


Failure = (CoolifyError, ExternalServiceError)


def _refreshing[T](db: Session, user: User, team: Team, call: Callable[[], T]) -> T:
    """Run ``call``. If the team's token lacks a permission the workbench uses (say Coolify
    added one, like delete), make the team a new token with all of them, then try again."""
    try:
        return call()
    except MissingPermissionError:
        if not service.can_auto_connect(db, user):
            raise
        service.connect_team(db, team, user)
        return call()


@router.get("/security", response_model=list[TeamSecurity])
def course_security(user: CurrentUser, db: DbSession) -> list[TeamSecurity]:
    """Every team's image-scan results and server patch status."""
    return service.course_security(db, list_teams(db), user)


@router.get("/summary", response_model=CourseSummary)
def course_summary(db: DbSession, refresh: bool = False) -> CourseSummary:
    """Every connected team's apps (status and security) and servers, kept for a minute."""
    return service.course_summary(db, list_teams(db), refresh=refresh)


@router.get("/teams/{team_id}/overview", response_model=PanelOverview)
def overview(team_id: int, user: CurrentUser, db: DbSession) -> PanelOverview:
    return service.overview(db, _team(db, team_id), user)


@router.post("/teams/{team_id}/connect", response_model=AutoConnectResult)
def connect_team(team_id: int, user: CurrentUser, db: DbSession) -> AutoConnectResult:
    """Make and save the team's own Coolify token, using your Coolify admin token.

    Logs in to the Coolify server with Coolify's SSH key for it and runs Coolify's own
    token code for the team's Coolify team (matched by its server's IP, then by name).
    """
    try:
        return service.connect_team(db, _team(db, team_id), user)
    except CoolifyError as err:
        _raise(err)


@router.post(
    "/teams/{team_id}/apps", response_model=apps.AppCreated, status_code=status.HTTP_201_CREATED
)
def create_app(
    team_id: int, body: apps.AppSpec, user: CurrentUser, db: DbSession
) -> apps.AppCreated:
    """Create (and deploy) an app in the team's Coolify. For a class activity, the
    dashboard calls this once per team with the same form."""
    team = _team(db, team_id)
    try:
        return _refreshing(db, user, team, lambda: apps.create_app(db, team, body))
    except Failure as err:
        _raise(err)


@router.post("/teams/{team_id}/resources/{kind}/{uuid}/{action}", response_model=ActionResult)
def resource_action(
    team_id: int,
    kind: ResourceKind,
    uuid: str,
    action: ResourceAction,
    user: CurrentUser,
    db: DbSession,
) -> ActionResult:
    """start / stop / restart, or redeploy (rebuild from scratch, pulling newer images)."""
    team = _team(db, team_id)
    try:
        return _refreshing(
            db, user, team, lambda: service.resource_action(db, team, kind, uuid, action)
        )
    except Failure as err:
        _raise(err)


@router.get("/teams/{team_id}/applications/{uuid}/logs", response_model=Logs)
def app_logs(
    team_id: int, uuid: str, db: DbSession, lines: Annotated[int, Query(ge=10, le=5000)] = 300
) -> Logs:
    try:
        return Logs(logs=service.logs(db, _team(db, team_id), uuid, lines))
    except Failure as err:
        _raise(err)


@router.get("/teams/{team_id}/applications/{uuid}/deployments", response_model=list[Deployment])
def app_deployments(team_id: int, uuid: str, db: DbSession) -> list[Deployment]:
    try:
        return service.deployments(db, _team(db, team_id), uuid)
    except Failure as err:
        _raise(err)


@router.get("/teams/{team_id}/deployments/{uuid}", response_model=DeploymentDetail)
def deployment(team_id: int, uuid: str, db: DbSession) -> DeploymentDetail:
    try:
        return service.deployment(db, _team(db, team_id), uuid)
    except Failure as err:
        _raise(err)


@router.post("/teams/{team_id}/deployments/{uuid}/cancel", response_model=ActionResult)
def cancel_deployment(team_id: int, uuid: str, user: CurrentUser, db: DbSession) -> ActionResult:
    team = _team(db, team_id)
    try:
        return _refreshing(db, user, team, lambda: service.cancel_deployment(db, team, uuid))
    except Failure as err:
        _raise(err)


@router.get("/teams/{team_id}/applications/{uuid}/envs", response_model=list[EnvVar])
def list_envs(team_id: int, uuid: str, db: DbSession) -> list[EnvVar]:
    try:
        return service.envs(db, _team(db, team_id), uuid)
    except Failure as err:
        _raise(err)


@router.post(
    "/teams/{team_id}/applications/{uuid}/envs",
    response_model=list[EnvVar],
    status_code=status.HTTP_201_CREATED,
)
def create_env(
    team_id: int, uuid: str, body: EnvWrite, user: CurrentUser, db: DbSession
) -> list[EnvVar]:
    team = _team(db, team_id)
    try:
        _refreshing(db, user, team, lambda: service.save_env(db, team, uuid, body, create=True))
        return service.envs(db, team, uuid)
    except Failure as err:
        _raise(err)


@router.patch("/teams/{team_id}/applications/{uuid}/envs", response_model=list[EnvVar])
def update_env(
    team_id: int, uuid: str, body: EnvWrite, user: CurrentUser, db: DbSession
) -> list[EnvVar]:
    """Change a variable's value, found by its key (that's how Coolify updates them)."""
    team = _team(db, team_id)
    try:
        _refreshing(db, user, team, lambda: service.save_env(db, team, uuid, body, create=False))
        return service.envs(db, team, uuid)
    except Failure as err:
        _raise(err)


@router.delete("/teams/{team_id}/applications/{uuid}/envs/{env_uuid}", response_model=list[EnvVar])
def delete_env(
    team_id: int, uuid: str, env_uuid: str, user: CurrentUser, db: DbSession
) -> list[EnvVar]:
    team = _team(db, team_id)
    try:
        _refreshing(db, user, team, lambda: service.delete_env(db, team, uuid, env_uuid))
        return service.envs(db, team, uuid)
    except Failure as err:
        _raise(err)


@router.get(
    "/teams/{team_id}/resources/{kind}/{uuid}/vulnerabilities", response_model=ResourceFindings
)
def vulnerabilities(team_id: int, kind: ResourceKind, uuid: str, db: DbSession) -> ResourceFindings:
    try:
        return service.findings(db, _team(db, team_id), kind, uuid)
    except Failure as err:
        _raise(err)


@router.put("/teams/{team_id}/servers/{uuid}/image-scanning", status_code=204)
def set_image_scanning(
    team_id: int, uuid: str, body: ImageScanningUpdate, user: CurrentUser, db: DbSession
) -> None:
    """Turn Coolify's automatic image scanning (daily and after deploys) on or off."""
    team = _team(db, team_id)
    try:
        _refreshing(
            db, user, team, lambda: service.set_image_scanning(db, team, uuid, body.enabled)
        )
    except Failure as err:
        _raise(err)


@router.post("/teams/{team_id}/servers/{uuid}/docker-cleanup", response_model=ActionResult)
def docker_cleanup(team_id: int, uuid: str, user: CurrentUser, db: DbSession) -> ActionResult:
    team = _team(db, team_id)
    try:
        return _refreshing(db, user, team, lambda: service.docker_cleanup(db, team, uuid))
    except Failure as err:
        _raise(err)


@router.post(
    "/teams/{team_id}/servers/{uuid}/jobs",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_job(
    team_id: int,
    uuid: str,
    body: JobStart,
    background: BackgroundTasks,
    user: CurrentUser,
    db: DbSession,
) -> JobRead:
    """Start a patch check, patching, or an image scan on the server, over SSH.

    Returns right away; poll ``GET /teams/{team_id}/jobs/{id}`` for progress.
    """
    try:
        job = service.start_job(db, _team(db, team_id), uuid, body.kind, user)
    except Failure as err:
        _raise(err)
    background.add_task(service.run_job, job.id)
    return service.job_read(db, job)


class LeftoverPick(BaseModel):
    kind: str
    id: str


class LeftoversRemove(BaseModel):
    items: list[LeftoverPick]


@router.post(
    "/teams/{team_id}/servers/{uuid}/leftovers/remove",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def remove_leftovers(
    team_id: int,
    uuid: str,
    body: LeftoversRemove,
    background: BackgroundTasks,
    user: CurrentSuperuser,
    db: DbSession,
) -> JobRead:
    """Remove leftovers picked from a scan (superusers). Each is checked again first."""
    if not body.items:
        raise HTTPException(status_code=400, detail="Pick something to remove.")
    try:
        job = service.start_job(
            db,
            _team(db, team_id),
            uuid,
            "leftovers_remove",
            user,
            {"items": [i.model_dump() for i in body.items]},
        )
    except Failure as err:
        _raise(err)
    background.add_task(service.run_job, job.id)
    return service.job_read(db, job)


class CleanupSettings(BaseModel):
    # Coolify's own scheduled Docker cleanup also removes unused networks / volumes.
    delete_unused_networks: bool
    delete_unused_volumes: bool


@router.put("/teams/{team_id}/servers/{uuid}/cleanup-settings", response_model=CleanupSettings)
def set_cleanup_settings(
    team_id: int, uuid: str, body: CleanupSettings, user: CurrentSuperuser, db: DbSession
) -> CleanupSettings:
    """Have Coolify's scheduled cleanup also remove unused networks (and volumes)."""
    try:
        client = service.client_for(db, _team(db, team_id))
        saved = client.set_cleanup_settings(uuid, body.model_dump())
    except Failure as err:
        _raise(err)
    return CleanupSettings(
        delete_unused_networks=bool(
            saved.get("delete_unused_networks", body.delete_unused_networks)
        ),
        delete_unused_volumes=bool(saved.get("delete_unused_volumes", body.delete_unused_volumes)),
    )


class ProxySaved(BaseModel):
    proxy: proxy.ProxyInfo
    message: str


@router.get("/teams/{team_id}/servers/{uuid}/proxy", response_model=proxy.ProxyInfo)
def get_proxy(team_id: int, uuid: str, db: DbSession) -> proxy.ProxyInfo:
    """The server's proxy (Traefik): status, configuration, and the newest Traefik."""
    try:
        return proxy.info(db, _team(db, team_id), uuid)
    except Failure as err:
        _raise(err)


@router.put("/teams/{team_id}/servers/{uuid}/proxy", response_model=ProxySaved)
def save_proxy(
    team_id: int, uuid: str, body: proxy.ProxyWrite, user: CurrentSuperuser, db: DbSession
) -> ProxySaved:
    """Save a new proxy configuration (superusers), optionally restarting the proxy.
    The configuration it replaces is kept, for Undo."""
    try:
        info, message = proxy.save(
            db, _team(db, team_id), uuid, body.configuration, user, restart=body.restart
        )
    except Failure as err:
        _raise(err)
    return ProxySaved(proxy=info, message=message)


@router.post("/teams/{team_id}/servers/{uuid}/proxy/undo", response_model=ProxySaved)
def undo_proxy(
    team_id: int, uuid: str, user: CurrentSuperuser, db: DbSession, restart: bool = True
) -> ProxySaved:
    """Put back the configuration the last change replaced (superusers), and restart."""
    try:
        info, message = proxy.undo(db, _team(db, team_id), uuid, user, restart=restart)
    except Failure as err:
        _raise(err)
    return ProxySaved(proxy=info, message=message)


@router.get("/teams/{team_id}/servers/{uuid}/proxy/sites", response_model=proxy.ProxySites)
def proxy_sites(team_id: int, uuid: str, db: DbSession) -> proxy.ProxySites:
    """The containers the proxy routes to (read over SSH), whether Traefik serves each,
    and what their sites answer. For checking things after changing the proxy."""
    try:
        return proxy.sites(db, _team(db, team_id), uuid)
    except Failure as err:
        _raise(err)


@router.get("/teams/{team_id}/servers/{uuid}/proxy/logs", response_model=proxy.ProxyLogs)
def proxy_logs(
    team_id: int, uuid: str, db: DbSession, lines: int = Query(200, ge=10, le=2000)
) -> proxy.ProxyLogs:
    """The proxy container's log (read over SSH): why Traefik can't route a site."""
    try:
        return proxy.logs(db, _team(db, team_id), uuid, lines)
    except Failure as err:
        _raise(err)


@router.post("/teams/{team_id}/servers/{uuid}/proxy/restart", response_model=ActionResult)
def restart_proxy(team_id: int, uuid: str, user: CurrentSuperuser, db: DbSession) -> ActionResult:
    """Restart the server's proxy (superusers). The team's apps blip while it restarts."""
    try:
        return ActionResult(message=proxy.restart(db, _team(db, team_id), uuid))
    except Failure as err:
        _raise(err)


@router.get("/server-options", response_model=servers.ServerOptions)
def server_options(user: CurrentSuperuser, db: DbSession) -> servers.ServerOptions:
    """Regions and sizes (with prices) for a new team server, and the usual choice."""
    try:
        return servers.options(db, user)
    except Failure as err:
        _raise(err)


@router.post(
    "/teams/{team_id}/setup-server",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def setup_server(
    team_id: int,
    body: servers.ServerSetup,
    background: BackgroundTasks,
    user: CurrentSuperuser,
    db: DbSession,
) -> JobRead:
    """Set up the team's server: Coolify team and token, SSH key, a new droplet (or an
    existing server), added to Coolify, with DNS. Superusers; a droplet costs money."""
    try:
        job = servers.start(db, _team(db, team_id), body, user)
    except Failure as err:
        _raise(err)
    background.add_task(servers.run, job.id)
    return service.job_read(db, job)


@router.get("/teams/{team_id}/jobs/{job_id}", response_model=JobRead)
def get_job(team_id: int, job_id: int, db: DbSession) -> JobRead:
    try:
        return service.get_job(db, _team(db, team_id), job_id)
    except CoolifyError as err:
        _raise(err)


@router.post("/teams/{team_id}/api", response_model=ApiResponse)
def coolify_api(team_id: int, body: ApiRequest, user: CurrentUser, db: DbSession) -> ApiResponse:
    """Call the team's Coolify API directly, for anything the panel has no screen for
    (everything Coolify's MCP does goes through these same routes).

    Reading is open to any logged-in user; anything that changes Coolify needs a superuser.
    """
    if body.method != "GET" and not user.is_superuser:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only superusers can change things this way."
        )
    team = _team(db, team_id)
    try:
        code, data = service.client_for(db, team).raw(body.method, body.path, body.body)
        if is_missing_permission(code, data) and service.can_auto_connect(db, user):
            # A permission the team's token was made without: make it a new one, retry.
            service.connect_team(db, team, user)
            code, data = service.client_for(db, team).raw(body.method, body.path, body.body)
    except Failure as err:
        _raise(err)
    return ApiResponse(status=code, data=data)


module = ToolModule(
    id="coolify",
    name="Coolify",
    description="Deploy each team's project, manage environment variables, and watch deployments.",
    router=router,
    credentials=[
        CredentialSpec(
            key="coolify_url",
            label="Coolify dashboard address",
            description=(
                "The address of the course's Coolify dashboard, the page you log in to, "
                "e.g. https://coolify.example.edu. Shared by everyone."
            ),
            scope=CredentialScope.SYSTEM,
            placeholder="https://coolify.example.edu",
        ),
        CredentialSpec(
            key=service.ADMIN_TOKEN_KEY,
            label="Coolify admin token",
            description=(
                "Optional, and lets the workbench connect every team to Coolify by itself. A "
                "token from your main Coolify team (the one that owns the Coolify server) with "
                "the root permission. It's used to log in to the Coolify server and create each "
                "team's own token. Coolify's API must be on (Settings → Advanced → API and MCP)."
            ),
            scope=CredentialScope.USER,
            help_url="https://coolify.io/docs/api-reference/authorization",
            placeholder="1|...",
            required=False,
        ),
        CredentialSpec(
            key=service.TOKEN_KEY,
            label="Coolify API token",
            description=(
                "This team's own token. In Coolify, switch to the team, then Keys & Tokens → "
                "API tokens. Give it read, read:sensitive, write, deploy, and delete; you must be "
                "an admin of the Coolify team for logs, environment values, and server patching. "
                "Coolify's API must be on (Settings → Advanced → API and MCP)."
            ),
            scope=CredentialScope.TEAM,
            help_url="https://coolify.io/docs/api-reference/authorization",
            placeholder="1|...",
        ),
    ],
    team_service=TeamService(
        resource_name="server",
        summary=(
            "Finds the team's DigitalOcean droplet (named or tagged after the team, e.g. "
            "BeforeDawn) and links Coolify, noting which server is theirs. In Coolify, pick "
            "the team in the team menu. Droplets are never created or changed."
        ),
        find=find_team_server,
    ),
)
