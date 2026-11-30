"""Creating apps in a team's Coolify, for one team or every team in a class activity.

One form fills in everything Coolify asks for (repository, branch, build pack, port,
domain, environment and build variables). For each team the workbench then:

1. picks the repository (the team's project repo, the one on its card, or one given),
2. finds or creates the project and environment, and uses the team's server,
3. creates the app, through the team's GitHub App when it can read the repository
   (so private repos work), otherwise as a public repository,
4. sets the variables, adds a DNS record for the domain (when DNS is set up), and
5. deploys it.

Running it again for a team that already has an app with that name and repository
links the existing one instead of making a second.
"""

import re
from typing import Literal

from fastapi import status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core import http
from app.core.http import ExternalServiceError
from app.core.naming import slugify
from app.modules.coolify.client import CoolifyClient
from app.modules.coolify.service import CoolifyError, client_for, deployed_repos, github_repo
from app.teams.models import Team

BuildPack = Literal["nixpacks", "railpack", "static", "dockerfile", "dockercompose"]
RepoSource = Literal["project", "card", "url"]
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def parse_vars(text: str) -> list[tuple[str, str]]:
    """KEY=value lines (blank lines and # comments skipped) -> [(key, value)]."""
    out: list[tuple[str, str]] = []
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not _KEY.match(key):
            raise ValueError(f"Line {n}: write each variable as NAME=value")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out.append((key, value))
    return out


class AppSpec(BaseModel):
    """What to create. ``{team}`` in the name, domain, or repository URL becomes the
    team's name in lower case with hyphens (Before Dawn -> before-dawn)."""

    name: str = Field(min_length=1, max_length=100)
    repo_source: RepoSource = "project"
    # Used when repo_source is "url": e.g. https://github.com/org/{team}-activity
    repo_url: str = Field(default="", max_length=500)
    branch: str = Field(default="main", min_length=1, max_length=200)
    build_pack: BuildPack = "nixpacks"
    port: str = Field(default="3000", max_length=100)
    # e.g. https://{team}-act3.cs4535.cloud (empty: Coolify makes one up)
    domain: str = Field(default="", max_length=500)
    # For docker compose: the compose service the domain points at.
    compose_service: str = Field(default="", max_length=100)
    base_directory: str = Field(default="/", max_length=500)
    project: str = Field(default="Class activities", min_length=1, max_length=100)
    environment: str = Field(default="production", min_length=1, max_length=100)
    env: str = Field(default="", max_length=65535)
    build_env: str = Field(default="", max_length=65535)
    deploy: bool = True

    @field_validator("env", "build_env")
    @classmethod
    def _check_vars(cls, v: str) -> str:
        parse_vars(v)
        return v

    @field_validator("port")
    @classmethod
    def _check_port(cls, v: str) -> str:
        v = v.replace(" ", "")
        if v and not re.fullmatch(r"\d{1,5}(,\d{1,5})*", v):
            raise ValueError("Use a port number, e.g. 3000 (or several: 3000,8080)")
        return v


class AppCreated(BaseModel):
    team_id: int
    app_uuid: str
    name: str
    repository: str
    # "github-app" (the team's GitHub App, for private repos) or "public".
    source: str
    domain: str | None = None
    deployment_uuid: str | None = None
    already_existed: bool = False
    notes: list[str] = []


def _fill(template: str, team: Team) -> str:
    return template.replace("{team}", slugify(team.name) or f"team-{team.id}").strip()


def _repository(db: Session, team: Team, spec: AppSpec) -> str:
    """ "owner/name" for GitHub repositories, else the URL as given."""
    if spec.repo_source == "url":
        url = _fill(spec.repo_url, team)
        if not url:
            raise CoolifyError("Enter the repository to deploy.")
        return github_repo(url) or url
    if spec.repo_source == "card":
        link = next((x for x in team.links if x.service_id == "github"), None)
        repo = github_repo(link.url.split("github.com/", 1)[-1]) if link else None
        if not repo:
            raise CoolifyError(f"{team.name} has no GitHub repository on its card.")
        return repo
    repos = list(deployed_repos(db, team))
    if not repos:
        raise CoolifyError(
            f"Couldn't tell {team.name}'s project repository: none of its Coolify apps "
            "deploy from GitHub yet. Pick the repository on its card, or enter one."
        )
    return repos[0]


def _server_uuid(client: CoolifyClient, team: Team) -> tuple[str, str]:
    servers = [s for s in client.servers() if s.get("uuid")]
    usable = [s for s in servers if (s.get("settings") or {}).get("is_usable", True)]
    choices = usable or servers
    if not choices:
        raise CoolifyError(f"{team.name} has no server in Coolify yet. Set one up first.")
    return str(choices[0]["uuid"]), str(choices[0].get("ip") or "")


def _project_uuid(client: CoolifyClient, spec: AppSpec) -> str:
    for p in client.projects():
        if str(p.get("name", "")).strip().lower() == spec.project.strip().lower():
            uuid = str(p["uuid"])
            break
    else:
        uuid = client.create_project(spec.project, "Created by Course Workbench")
    names = {str(e.get("name", "")).lower() for e in client.environments(uuid)}
    if spec.environment.lower() not in names:
        client.create_environment(uuid, spec.environment)
    return uuid


def _github_app(client: CoolifyClient, repo: str) -> str | None:
    """The uuid of the team's GitHub App that can read ``repo``, if any."""
    for app in client.github_apps():
        if not app.get("uuid") or app.get("id") is None:
            continue
        try:
            readable = client.github_app_repos(app["id"])
        except ExternalServiceError:
            continue
        if repo.lower() in {r.lower() for r in readable}:
            return str(app["uuid"])
    return None


def _is_public(repo: str) -> bool:
    """Whether anyone can read the GitHub repository (GitHub hides private ones)."""
    try:
        data = http.request_json("GET", f"https://api.github.com/repos/{repo}", timeout=10)
    except http.HttpError:
        return False
    return isinstance(data, dict) and data.get("private") is False


def _existing(client: CoolifyClient, name: str, repo: str) -> str | None:
    for app in client.resources("applications"):
        same_repo = (
            github_repo(app.get("git_repository")) or str(app.get("git_repository"))
        ) == repo
        if str(app.get("name", "")).lower() == name.lower() and same_repo:
            return str(app.get("uuid"))
    return None


def create_app(db: Session, team: Team, spec: AppSpec) -> AppCreated:
    """Create (and deploy) the app in the team's Coolify. See the module docstring."""
    client = client_for(db, team)
    repo = _repository(db, team, spec)
    name = _fill(spec.name, team)
    domain = _fill(spec.domain, team)
    if domain and "://" not in domain:
        domain = f"https://{domain}"
    notes: list[str] = []
    try:
        existing = _existing(client, name, repo)
        if existing:
            return AppCreated(
                team_id=team.id,
                app_uuid=existing,
                name=name,
                repository=repo,
                source="",
                domain=domain or None,
                already_existed=True,
                notes=[f"{team.name} already has {name}, so nothing new was made."],
            )
        server_uuid, server_ip = _server_uuid(client, team)
        project_uuid = _project_uuid(client, spec)
        is_github = github_repo(repo) == repo
        app_uuid = _github_app(client, repo) if is_github else None
        body: dict[str, object] = {
            "project_uuid": project_uuid,
            "server_uuid": server_uuid,
            "environment_name": spec.environment,
            "git_branch": spec.branch,
            "build_pack": spec.build_pack,
            "name": name,
            "base_directory": spec.base_directory or "/",
            "instant_deploy": False,
        }
        if spec.port:
            body["ports_exposes"] = spec.port
        if domain and spec.build_pack == "dockercompose":
            if not spec.compose_service:
                raise CoolifyError(
                    "For docker compose, say which compose service the domain points at."
                )
            body["docker_compose_domains"] = [{"name": spec.compose_service, "domain": domain}]
        elif domain:
            body["domains"] = domain
        if app_uuid:
            body.update(github_app_uuid=app_uuid, git_repository=repo)
            created = client.create_application("private-github-app", body)
            source = "github-app"
        else:
            url = f"https://github.com/{repo}" if is_github else repo
            body["git_repository"] = url
            created = client.create_application("public", body)
            source = "public"
            if is_github and not _is_public(repo):
                notes.append(
                    f"{team.name}'s GitHub App in Coolify can't read {repo}, so it was added "
                    "as a public repository. If it's private, the build will fail until the "
                    "app is given access."
                )
        variables = [
            {"key": k, "value": v, "is_runtime": True, "is_buildtime": True}
            for k, v in parse_vars(spec.env)
        ] + [
            {"key": k, "value": v, "is_runtime": False, "is_buildtime": True}
            for k, v in parse_vars(spec.build_env)
        ]
        client.set_envs(created, variables)
        if domain:
            from app.modules.dns.module import ensure_address

            note = ensure_address(db, domain, server_ip)
            if note:
                notes.append(note)
        deployment = client.deploy(created) if spec.deploy else ""
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    return AppCreated(
        team_id=team.id,
        app_uuid=created,
        name=name,
        repository=repo,
        source=source,
        domain=domain or None,
        deployment_uuid=deployment or None,
        notes=notes,
    )
