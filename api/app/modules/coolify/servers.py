"""Setting up a team's server in one go (superusers only; a new droplet costs money).

As a background job the page follows, for the team:

1. its Coolify team: found on the course Coolify, or created there (over SSH, the same
   way team tokens are made), and the team's own Coolify token;
2. an SSH key in that Coolify team (an existing one, or a new one the workbench makes);
3. a new DigitalOcean droplet with that key (or an existing server's address instead);
4. the server added to the team's Coolify, which then installs Docker and its proxy;
5. a DNS name for it (``<team>.<course domain>``, when DNS is set up), and the team
   card's Coolify link.

Running it again picks up where it stopped: everything that already exists is reused.
"""

import base64
import hashlib
import json
import logging
import socket
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from fastapi import status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.http import ExternalServiceError
from app.core.naming import slugify
from app.credentials.service import get_system_credential, get_user_credential
from app.modules.coolify import ssh
from app.modules.coolify.client import CoolifyClient
from app.modules.coolify.models import ServerJob
from app.modules.coolify.service import (
    JOB_STALE_AFTER,
    CoolifyError,
    client_for,
    connect_team,
)
from app.modules.digitalocean import client as digitalocean
from app.teams.credentials import get_team_credential
from app.teams.models import Team, TeamLink
from app.users.models import User

logger = logging.getLogger(__name__)

DEFAULT_IMAGE = "ubuntu-24-04-x64"
KEY_NAME = "course-workbench"
BOOT_TIMEOUT_SECONDS = 300
VALIDATE_TIMEOUT_SECONDS = 600
# Seconds to wait between checks; tests set these to 0.
POLL_SECONDS = 5.0


class ServerSetup(BaseModel):
    # "new": a new DigitalOcean droplet. "existing": a server that's already running.
    mode: Literal["new", "existing"] = "new"
    region: str = Field(default="", max_length=50)
    size: str = Field(default="", max_length=50)
    image: str = Field(default=DEFAULT_IMAGE, max_length=100)
    # The droplet's name; empty: the team's name, e.g. before-dawn.
    name: str = Field(default="", max_length=100)
    # For "existing": its address (or a Cloudflare Tunnel hostname), SSH port and user.
    address: str = Field(default="", max_length=253)
    port: int = Field(default=22, ge=1, le=65535)
    user: str = Field(default="root", max_length=50)
    # The server is reached through a Cloudflare Tunnel (address is the tunnel hostname).
    tunnel: bool = False
    # e.g. "before-dawn" for before-dawn.cs4535.cloud; empty for no DNS record.
    dns_name: str = Field(default="", max_length=100)
    # The team already has a server and this is meant to be one more.
    another: bool = False


class ServerOptions(BaseModel):
    regions: list[dict[str, str]]
    sizes: list[dict[str, Any]]
    default_region: str
    default_size: str
    image: str


def _coolify_team_name(existing: list[str], team: Team) -> str:
    """Name like the course's other Coolify teams ("Before Dawn Practicum Team")."""
    suffix = " Practicum Team"
    if existing and sum(n.endswith(suffix) for n in existing) * 2 >= len(existing):
        return f"{team.name}{suffix}"
    return team.name


def options(db: Session, user: User) -> ServerOptions:
    """Regions and sizes for a new droplet, defaulting to what the teams' droplets use."""
    token = get_user_credential(db, user, "digitalocean_token")
    if token is None:
        raise CoolifyError("Add your DigitalOcean API token first.")
    try:
        droplets = digitalocean.list_droplets(token)
        regions = digitalocean.regions(token)
        sizes = digitalocean.sizes(token)
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    ips = set()
    for team in db.scalars(select(Team)):
        from app.modules.coolify.service import _droplet_ip

        ip = _droplet_ip(team)
        if ip:
            ips.add(ip)
    teams_droplets = [d for d in droplets if d.ip in ips] or droplets

    def most_common(values: list[str], fallback: str) -> str:
        values = [v for v in values if v]
        return max(set(values), key=values.count) if values else fallback

    region = most_common([d.region for d in teams_droplets], regions[0][0] if regions else "")
    size = most_common([d.size for d in teams_droplets], "s-2vcpu-4gb")
    return ServerOptions(
        regions=[{"value": slug, "label": name} for slug, name in regions],
        sizes=[
            {"value": s.slug, "label": s.label, "price": s.price_monthly, "regions": s.regions}
            for s in sorted(sizes, key=lambda s: s.price_monthly)
        ],
        default_region=region,
        default_size=size,
        image=DEFAULT_IMAGE,
    )


def start(db: Session, team: Team, spec: ServerSetup, user: User) -> ServerJob:
    if spec.mode == "existing" and not spec.address.strip():
        raise CoolifyError("Enter the server's address.")
    if spec.mode == "new" and (not spec.region or not spec.size):
        raise CoolifyError("Pick a region and a size for the new server.")
    if spec.mode == "new" and get_user_credential(db, user, "digitalocean_token") is None:
        raise CoolifyError("Add your DigitalOcean API token first.")
    if not spec.another:
        have = _existing_server(db, team)
        if have:
            raise CoolifyError(
                f"{team.name} already has a server ({have}). Choose Add another server to make "
                "one more.",
                status.HTTP_409_CONFLICT,
            )
    marker = f"new:{team.id}"
    since = datetime.now(UTC) - JOB_STALE_AFTER
    busy = db.scalar(
        select(ServerJob).where(
            ServerJob.server_uuid == marker,
            ServerJob.status == "running",
            ServerJob.created_at > since,
        )
    )
    if busy is not None:
        raise CoolifyError(
            f"{team.name}'s server is already being set up.", status.HTTP_409_CONFLICT
        )
    job = ServerJob(
        team_id=team.id,
        server_uuid=marker,
        server_name=spec.name or slugify(team.name),
        kind="setup_server",
        params=spec.model_dump_json(),
        started_by_id=user.id,
    )
    db.add(job)
    db.commit()
    return job


def _existing_server(db: Session, team: Team) -> str | None:
    """A short description of the team's current server, if it has one."""
    from app.modules.coolify.service import _droplet_ip

    if get_team_credential(db, team.id, "coolify_team_token") is not None:
        try:
            servers = client_for(db, team).servers()
        except (CoolifyError, ExternalServiceError):
            servers = []
        if servers:
            s = servers[0]
            return f"{s.get('name', 'server')}, {s.get('ip', '')}".strip(", ")
    ip = _droplet_ip(team)
    return f"droplet {ip}" if ip else None


def _same_name(a: str, b: str) -> bool:
    """ "Nimbus" and "nimbus", "BeforeDawn" and "before-dawn" are the same droplet name."""
    return slugify(a).replace("-", "") == slugify(b).replace("-", "")


# --- SSH keys -------------------------------------------------------------------------


def _public_key(private_key: str) -> str | None:
    key = ssh._load_key(private_key)
    return f"{key.get_name()} {key.get_base64()}" if key else None


def _md5_fingerprint(public_key: str) -> str:
    blob = base64.b64decode(public_key.split()[1])
    digest = hashlib.md5(blob, usedforsecurity=False).hexdigest()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def new_key_pair() -> tuple[str, str]:
    """A new ed25519 key: (private key in OpenSSH format, public key)."""
    key = ed25519.Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        .decode()
    )
    return private, public


def _team_key(client: CoolifyClient, log: Callable[[str], None]) -> tuple[str, str]:
    """(uuid, public key) of the SSH key the team's Coolify will use for the server."""
    for item in client.ssh_keys():
        name = str(item.get("name") or "")
        if name.startswith("github-app-") or not item.get("uuid"):
            continue  # a GitHub App's key, not a server key
        private = item.get("private_key")
        if not private:
            private = client._dict("GET", f"/security/keys/{item['uuid']}").get("private_key")
        public = _public_key(str(private or ""))
        if public:
            log(f"Using the team's SSH key in Coolify ({name}).")
            return str(item["uuid"]), public
    private, public = new_key_pair()
    uuid = client.add_key(KEY_NAME, private, "Made by Course Workbench for the team's servers")
    log("Made a new SSH key for the team in Coolify.")
    return uuid, public


# --- the job ----------------------------------------------------------------------------


def _wait_for_ssh(host: str, port: int, log: Callable[[str], None]) -> None:
    log(f"Waiting for {host} to accept SSH...")
    deadline = time.monotonic() + BOOT_TIMEOUT_SECONDS
    while True:
        try:
            with socket.create_connection((host, port), timeout=5):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise ExternalServiceError(
                    f"{host} didn't start accepting SSH connections in time."
                ) from None
            time.sleep(POLL_SECONDS)


def _link_server(db: Session, team: Team, user: User, droplet_id: str, label: str) -> None:
    dashboard = get_system_credential(db, "coolify_url") or ""
    link = next((x for x in team.links if x.service_id == "coolify"), None)
    if link is None:
        team.links.append(
            TeamLink(
                service_id="coolify",
                url=dashboard,
                label=label[:100],
                external_id=droplet_id,
                created_by_id=user.id,
            )
        )
    else:
        link.label, link.external_id = label[:100], droplet_id or link.external_id
    db.commit()


def _setup(
    db: Session, job: ServerJob, team: Team, user: User, log: Callable[[str], None]
) -> dict[str, Any]:
    spec = ServerSetup.model_validate_json(job.params or "{}")
    slug = slugify(team.name) or f"team-{team.id}"
    result: dict[str, Any] = {}

    # 1. The team's Coolify team and token.
    if get_team_credential(db, team.id, "coolify_team_token") is None:
        log("Connecting the team to its Coolify team (creating it if there isn't one)...")
        connected = connect_team(
            db, team, user, create_named=_coolify_team_name(_coolify_team_names(db, user), team)
        )
        log(connected.message)
    client = client_for(db, team)
    result["coolify_team"] = str(client.team().get("name") or "")

    # 2. Its SSH key.
    key_uuid, public_key = _team_key(client, log)

    # 3. The machine.
    droplet_id = ""
    if spec.mode == "new":
        token = get_user_credential(db, user, "digitalocean_token")
        if token is None:
            raise CoolifyError("Add your DigitalOcean API token first.")
        name = slugify(spec.name) or slug
        existing = next(
            (d for d in digitalocean.list_droplets(token, fresh=True) if _same_name(d.name, name)),
            None,
        )
        if existing is not None:
            log(f"Using the existing droplet {name}.")
            droplet = existing
        else:
            key_id = digitalocean.ssh_key_id(
                token, f"{KEY_NAME}-{slug}", public_key, _md5_fingerprint(public_key)
            )
            log(f"Creating the droplet {name} ({spec.size} in {spec.region})...")
            droplet = digitalocean.create_droplet(
                token,
                name=name,
                region=spec.region,
                size=spec.size,
                image=spec.image or DEFAULT_IMAGE,
                ssh_key=key_id,
                tags=["course-workbench", slug],
            )
        deadline = time.monotonic() + BOOT_TIMEOUT_SECONDS
        while droplet.ip is None or droplet.status != "active":
            if time.monotonic() > deadline:
                raise ExternalServiceError("The droplet didn't get an address in time.")
            time.sleep(POLL_SECONDS)
            droplet = digitalocean.get_droplet(token, droplet.id)
        log(f"The droplet is up at {droplet.ip}.")
        address, port, ssh_user, droplet_id = droplet.ip, 22, "root", droplet.id
        _wait_for_ssh(address, port, log)
    else:
        address, port, ssh_user = spec.address.strip(), spec.port, spec.user or "root"
        log(
            f"Using the existing server {address}. Its authorized_keys needs the team's key:\n"
            f"{public_key}"
        )
    result["address"] = address

    # 4. Into Coolify, which installs Docker and its proxy while validating.
    server = next((s for s in client.servers() if s.get("ip") == address), None)
    if server is None:
        log("Adding the server to the team's Coolify...")
        server_uuid = client.create_server(
            {
                "name": f"{team.name.lower()} server",
                "description": "Set up by Course Workbench",
                "ip": address,
                "port": port,
                "user": ssh_user,
                "private_key_uuid": key_uuid,
                "proxy_type": "traefik",
                "instant_validate": True,
            }
        )
    else:
        server_uuid = str(server["uuid"])
        log("The server is already in the team's Coolify.")
        client.validate_server(server_uuid)
    job.server_uuid = server_uuid
    db.commit()
    if spec.tunnel:
        client.set_cloudflare_tunnel(server_uuid, True)
        log("Marked the server as reached through a Cloudflare Tunnel.")
    log("Coolify is checking the server and installing Docker (this takes a few minutes)...")
    deadline = time.monotonic() + VALIDATE_TIMEOUT_SECONDS
    while True:
        settings = client.server(server_uuid).get("settings") or {}
        if settings.get("is_usable"):
            log("Coolify can deploy to the server now.")
            break
        if time.monotonic() > deadline:
            log(
                "Coolify hasn't finished setting up the server yet. Check it on the team's "
                "Coolify tab (Validate in Coolify retries)."
            )
            break
        time.sleep(POLL_SECONDS * 3)
    result["server_uuid"] = server_uuid

    # 5. DNS and the team's card.
    if spec.dns_name.strip() and spec.mode == "new":
        from app.modules.dns.module import ensure_address, full_name

        zone = get_system_credential(db, "dns_zone") or ""
        if zone:
            note = ensure_address(db, full_name(spec.dns_name, zone.strip(".").lower()), address)
            if note:
                log(note)
    if droplet_id:
        _link_server(db, team, user, droplet_id, f"{slugify(spec.name) or slug} · {address}")
    return result


def _coolify_team_names(db: Session, user: User) -> list[str]:
    """Names of the course Coolify's teams, as the user's admin token sees them (if it can)."""
    dashboard = get_system_credential(db, "coolify_url")
    admin = get_user_credential(db, user, "coolify_token")
    if dashboard is None or admin is None:
        return []
    try:
        status_code, teams = CoolifyClient(dashboard, admin).raw("GET", "/teams")
    except ExternalServiceError:
        return []
    if status_code != 200 or not isinstance(teams, list):
        return []
    return [str(t.get("name")) for t in teams if isinstance(t, dict) and t.get("id") != 0]


def run(job_id: int) -> None:
    """Runs in the background after the request that started the job has returned."""
    with SessionLocal() as db:
        job = db.get(ServerJob, job_id)
        team = db.get(Team, job.team_id) if job else None
        user = db.get(User, job.started_by_id) if job and job.started_by_id else None
        if job is None or team is None or user is None:
            return
        lines: list[str] = []

        def log(message: str) -> None:
            lines.append(message)
            job.log = "\n".join(lines)
            db.commit()

        try:
            job.result = json.dumps(_setup(db, job, team, user, log))
            job.status = "succeeded"
            log("Done.")
        except (ExternalServiceError, CoolifyError) as err:
            job.status, job.error = "failed", str(err)
        except Exception as err:
            logger.exception("Server setup %s failed", job_id)
            job.status, job.error = "failed", f"Unexpected error: {err}"
        job.finished_at = datetime.now(UTC)
        db.commit()
