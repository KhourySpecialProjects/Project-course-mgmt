"""A team server's proxy (Traefik, which Coolify runs in front of every app): its
configuration, saving a changed one, restarting it, and undoing the last change.

Every save is recorded with the configuration it replaced, so "Undo last change" can put
it back (e.g. if a new Traefik version doesn't start). Restarting the proxy briefly
interrupts all of the team's apps on that server, since all their traffic goes through it.
"""

import json
import re
import shlex
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import http
from app.core.cache import TtlCache
from app.core.http import ExternalServiceError
from app.modules.coolify import ssh
from app.modules.coolify.models import ServerJob
from app.modules.coolify.service import CoolifyError, client_for
from app.teams.models import Team
from app.users.models import User

_TRAEFIK_IMAGE = re.compile(r"""^(\s*image:\s*['"]?traefik:)([\w.\-]+)(['"]?\s*)$""", re.M)
_releases = TtlCache(3600)


class ProxyInfo(BaseModel):
    type: str | None
    status: str | None
    configuration: str | None
    # The Traefik image tag in the configuration, e.g. "v3.7".
    traefik: str | None = None
    # The newest Traefik release (e.g. "v3.8.0") and its minor tag (e.g. "v3.8").
    latest: str | None = None
    latest_minor: str | None = None
    # The last change saved from here: who, when, and the version it replaced.
    last_change: dict[str, Any] | None = None


class ProxyWrite(BaseModel):
    configuration: str = Field(min_length=10, max_length=200_000)
    restart: bool = False


def traefik_tag(configuration: str) -> str | None:
    m = _TRAEFIK_IMAGE.search(configuration or "")
    return m.group(2) if m else None


def with_traefik_tag(configuration: str, tag: str) -> str:
    """The configuration with its Traefik image set to ``tag`` (e.g. "v3.8")."""
    return _TRAEFIK_IMAGE.sub(lambda m: f"{m.group(1)}{tag}{m.group(3)}", configuration, count=1)


def latest_traefik() -> tuple[str | None, str | None]:
    """The newest stable Traefik release on GitHub, and its minor tag (best effort)."""

    def load() -> tuple[str | None, str | None]:
        try:
            data = http.request_json(
                "GET",
                "https://api.github.com/repos/traefik/traefik/releases?per_page=30",
                timeout=10,
            )
        except http.HttpError:
            return None, None
        best: tuple[int, ...] | None = None
        tag = None
        for rel in data if isinstance(data, list) else []:
            name = str(rel.get("tag_name") or "")
            m = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", name)
            if not m or rel.get("prerelease") or rel.get("draft"):
                continue
            version = tuple(int(x) for x in m.groups())
            if best is None or version > best:
                best, tag = version, name
        return (tag, f"v{best[0]}.{best[1]}") if best else (None, None)

    result: tuple[str | None, str | None] = _releases.get("traefik", load)
    return result


def _last_change(db: Session, team: Team, server_uuid: str) -> ServerJob | None:
    return db.scalar(
        select(ServerJob)
        .where(
            ServerJob.team_id == team.id,
            ServerJob.server_uuid == server_uuid,
            ServerJob.kind == "proxy_config",
        )
        .order_by(ServerJob.id.desc())
    )


def info(db: Session, team: Team, server_uuid: str) -> ProxyInfo:
    try:
        data = client_for(db, team).proxy(server_uuid)
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    configuration = data.get("configuration")
    latest, latest_minor = latest_traefik()
    change = _last_change(db, team, server_uuid)
    last = None
    if change is not None:
        before = (json.loads(change.params) if change.params else {}).get("before") or ""
        who = db.get(User, change.started_by_id) if change.started_by_id else None
        last = {
            "at": change.created_at.isoformat(),
            "by": (who.full_name or who.email) if who else None,
            "replaced_traefik": traefik_tag(before),
            "can_undo": bool(before) and before != configuration,
        }
    return ProxyInfo(
        type=data.get("proxy_type"),
        status=data.get("status"),
        configuration=configuration,
        traefik=traefik_tag(configuration or ""),
        latest=latest,
        latest_minor=latest_minor,
        last_change=last,
    )


def save(
    db: Session, team: Team, server_uuid: str, configuration: str, user: User, *, restart: bool
) -> tuple[ProxyInfo, str]:
    """Save a new proxy configuration (keeping the old one to undo), and restart if asked."""
    client = client_for(db, team)
    try:
        before = str(client.proxy(server_uuid).get("configuration") or "")
        client.save_proxy_configuration(server_uuid, configuration)
        message = "Saved."
        if restart:
            message = str(
                client.restart_proxy(server_uuid).get("message") or "Proxy restart queued."
            )
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    server_name = next(
        (str(s.get("name", "")) for s in client.servers() if s.get("uuid") == server_uuid), ""
    )
    db.add(
        ServerJob(
            team_id=team.id,
            server_uuid=server_uuid,
            server_name=server_name,
            kind="proxy_config",
            status="succeeded",
            params=json.dumps({"before": before, "after": configuration}),
            result=json.dumps({"message": message, "restarted": restart}),
            log=f"Proxy configuration saved{' and restart queued' if restart else ''}.",
            started_by_id=user.id,
            heartbeat_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
    )
    db.commit()
    return info(db, team, server_uuid), message


def undo(
    db: Session, team: Team, server_uuid: str, user: User, *, restart: bool
) -> tuple[ProxyInfo, str]:
    change = _last_change(db, team, server_uuid)
    before = (json.loads(change.params) if change and change.params else {}).get("before")
    if not before:
        raise CoolifyError("There's no saved change to undo.", status.HTTP_404_NOT_FOUND)
    return save(db, team, server_uuid, before, user, restart=restart)


def restart(db: Session, team: Team, server_uuid: str) -> str:
    try:
        data = client_for(db, team).restart_proxy(server_uuid)
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    return str(data.get("message") or "Proxy restart queued.")


# --- Which sites the proxy serves, and whether they answer --------------------------

_HOST = re.compile(r"Host\(\s*`([^`]+)`")
_HOSTNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
PROXY_CONTAINER = "coolify-proxy"
# One line per container: name, state, labels, networks (tab-separated JSON).
_INSPECT = (
    "docker ps -aq | xargs -r docker inspect --format "
    "'{{json .Name}}\t{{json .State}}\t{{json .Config.Labels}}\t{{json .NetworkSettings.Networks}}'"
)
# Asks a site ("ask <host> https|http") through the proxy as a visitor would, and for
# https whether the certificate it gets is Traefik's own default one (which it serves
# for a site it has no route for).
_ASK_SITE = r"""ask() {
  code=$(curl -sk -o /dev/null --max-time 10 -w '%{http_code}' "$2://$1/" 2>/dev/null)
  cert=unknown
  if [ "$2" = https ]; then
    sub=$(echo | timeout 10 openssl s_client -connect "$1:443" -servername "$1" 2>/dev/null \
      | openssl x509 -noout -subject 2>/dev/null)
    case "$sub" in *"TRAEFIK DEFAULT CERT"*) cert=default ;; "") ;; *) cert=ok ;; esac
  fi
  printf '%s %s %s\n' "$1" "${code:-000}" "$cert"
}
"""
_ROUTER_LABEL = re.compile(r"^traefik\.http\.routers\.([^.]+)\.(.+)$")
ACCESS_LOG = "/data/coolify/proxy/access.log"
# From the proxy's access log (and its rotated copies, oldest first), per site: the last
# five answers and the last good one (from the app's own route, not a no-route 404 or
# Coolify's catch-all). Only the time, status and route leave the server,
# never visitors' addresses. Prints "host R|OK time status router".
_HISTORY = r"""L=%(log)s
{ for i in 5 4 3 2 1; do [ -f "$L.$i.gz" ] && zcat "$L.$i.gz"; done; [ -f "$L" ] && cat "$L"; } \
  2>/dev/null | awk -v hosts=%(hosts)s '
BEGIN { n = split(hosts, H, " "); for (i = 1; i <= n; i++) want[H[i]] = 1 }
{
  if (since == "" && match($0, /"time":"[^"]*"/)) since = substr($0, RSTART + 8, RLENGTH - 9)
  if (!match($0, /"RequestHost":"[^"]*"/)) next
  h = substr($0, RSTART + 15, RLENGTH - 16); if (!(h in want)) next
  s = 0; r = "-"; t = "-"
  if (match($0, /"DownstreamStatus":[0-9]+/)) s = substr($0, RSTART + 19, RLENGTH - 19) + 0
  if (match($0, /"RouterName":"[^"]*"/)) r = substr($0, RSTART + 14, RLENGTH - 15)
  if (match($0, /"time":"[^"]*"/)) t = substr($0, RSTART + 8, RLENGTH - 9)
  row = t " " s " " r; c[h]++; rec[h, c[h] %% 5] = row
  if (s > 0 && s < 500 && r != "-" && r !~ /^catchall/) ok[h] = row
}
END {
  if (since != "") print "-", "SINCE", since, 0, "-"
  for (h in want) {
    m = c[h]; for (i = (m > 5 ? m - 4 : 1); i <= m; i++) print h, "R", rec[h, i %% 5]
    if (h in ok) print h, "OK", ok[h]
  }
}'
"""


class Visit(BaseModel):
    """One answer from the proxy's access log."""

    at: str
    status: int
    # The Traefik route that answered, e.g. "https-0-abc@docker"; "catchall@file" means
    # Traefik had no route for the site.
    router: str | None = None


class Site(BaseModel):
    host: str
    # Whether it has an https route (else it's asked, and shown, over plain http).
    https: bool = True
    # The HTTP status the site answers with (asked from the server itself), None if none.
    status: int | None = None
    # False when it gets Traefik's default certificate (no route for the site); True for
    # a real certificate; None if unknown.
    cert_ok: bool | None = None
    # From the proxy's access log: the last few answers, and the last good one (by the
    # app's own route, status under 500), which shows whether it worked before a change.
    recent: list[Visit] = []
    last_ok: Visit | None = None


class RoutedContainer(BaseModel):
    name: str
    app: str | None = None
    state: str
    # healthy / unhealthy / starting; None if the container has no health check.
    health: str | None = None
    # How many health checks in a row have failed (with the interval, how long it's been).
    failing_streak: int | None = None
    started_at: str | None = None
    # Whether it shares a Docker network with the proxy (None if the proxy wasn't found).
    # Coolify connects the proxy to each app's network; without it Traefik can't reach it.
    on_proxy_network: bool | None = None
    # The app's networks the proxy isn't on.
    missing_networks: list[str] = []
    # Whether Traefik sends it traffic: it skips containers that aren't running, those
    # with a health check that isn't passing, and it can't reach ones off its networks.
    served: bool
    sites: list[Site]


class ProxySites(BaseModel):
    containers: list[RoutedContainer]
    # The networks the proxy container is on.
    proxy_networks: list[str] = []
    # How far back the proxy's access log goes (its first entry's time).
    log_since: str | None = None


def _server_shell(db: Session, team: Team, server_uuid: str) -> ssh.Shell:
    client = client_for(db, team)
    server = client.server(server_uuid)
    return ssh.connect(
        ssh.SshTarget(
            host=str(server.get("ip", "")),
            port=int(server.get("port") or 22),
            user=str(server.get("user") or "root"),
            private_keys=client.private_keys(),
        )
    )


def _inspected(output: str) -> list[tuple[str, dict[str, Any], dict[str, Any], list[str]]]:
    rows = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        try:
            name, state, labels, networks = (json.loads(p) for p in parts)
        except ValueError:
            continue
        if not isinstance(state, dict) or not isinstance(labels, dict):
            continue
        nets = sorted(networks) if isinstance(networks, dict) else []
        rows.append((str(name).lstrip("/"), state, labels, nets))
    return rows


def _routed(output: str) -> tuple[list[RoutedContainer], list[str]]:
    rows = _inspected(output)
    proxy_nets = next((n for name, _, _, n in rows if name == PROXY_CONTAINER), None)
    found = []
    for name, state, labels, nets in rows:
        if name == PROXY_CONTAINER:
            continue
        if str(labels.get("traefik.enable", "")).lower() != "true":
            continue
        # Each route's rule, and whether it's https (TLS, or the https entry point): a
        # site that only has plain-http routes is asked over http.
        routers: dict[str, dict[str, str]] = {}
        for key, value in labels.items():
            m = _ROUTER_LABEL.match(key)
            if m:
                routers.setdefault(m.group(1), {})[m.group(2).lower()] = str(value)
        hosts: list[str] = []
        secure: set[str] = set()
        for router in routers.values():
            entry = router.get("entrypoints", "").lower()
            tls = (
                router.get("tls", "").lower() == "true"
                or "tls.certresolver" in router
                or "https" in entry
                or "websecure" in entry
            )
            for h in _HOST.findall(router.get("rule", "")):
                if h not in hosts:
                    hosts.append(h)
                if tls:
                    secure.add(h)
        raw_check = state.get("Health")
        check: dict[str, Any] = raw_check if isinstance(raw_check, dict) else {}
        health = check.get("Status") or None
        running = state.get("Status") == "running"
        reachable = None if proxy_nets is None else bool(set(nets) & set(proxy_nets))
        missing = [n for n in nets if n not in proxy_nets] if proxy_nets is not None else []
        found.append(
            RoutedContainer(
                name=name,
                app=labels.get("coolify.resourceName") or labels.get("coolify.name"),
                state=str(state.get("Status") or "unknown"),
                health=health,
                failing_streak=check.get("FailingStreak") if health else None,
                started_at=state.get("StartedAt"),
                on_proxy_network=reachable,
                missing_networks=missing,
                served=running and health in (None, "healthy") and reachable is not False,
                sites=[Site(host=h, https=h in secure) for h in hosts if _HOSTNAME.match(h)],
            )
        )
    return sorted(found, key=lambda c: (c.served, c.name)), proxy_nets or []


def _check_sites(shell: ssh.Shell, wanted: dict[str, bool]) -> dict[str, Site]:
    """Ask each site (host -> https?) from the server itself, in parallel, through the
    proxy as visitors do (``-k``, so a site with a bad certificate still shows its answer)."""
    if not wanted:
        return {}
    asks = " ".join(
        f"ask {shlex.quote(h)} {'https' if https else 'http'} &" for h, https in wanted.items()
    )
    _, out = shell.run(f"{_ASK_SITE}{asks} wait", timeout=60)
    sites = {}
    for line in out.splitlines():
        words = line.split()
        if len(words) != 3 or words[0] not in wanted:
            continue
        host, code, cert = words
        status_ = int(code) if code.isdigit() and int(code) else None
        sites[host] = Site(
            host=host,
            https=wanted[host],
            status=status_,
            cert_ok={"ok": True, "default": False}.get(cert) if status_ else None,
        )
    return sites


History = dict[str, tuple[list[Visit], Visit | None]]


def _history(shell: ssh.Shell, hosts: list[str]) -> tuple[History, str | None]:
    """Each site's last answers and its last good one, from the proxy's access log, and
    how far back the log goes."""
    if not hosts:
        return {}, None
    command = _HISTORY % {"log": shlex.quote(ACCESS_LOG), "hosts": shlex.quote(" ".join(hosts))}
    _, out = shell.run(command, timeout=120)
    found: History = {h: ([], None) for h in hosts}
    since = None
    for line in out.splitlines():
        words = line.split()
        if len(words) == 5 and words[:2] == ["-", "SINCE"]:
            since = words[2]
            continue
        if len(words) != 5 or words[0] not in found or not words[3].isdigit():
            continue
        host, kind, at, code, router = words
        visit = Visit(at=at, status=int(code), router=None if router == "-" else router)
        recent, last_ok = found[host]
        if kind == "R":
            recent.append(visit)
        elif kind == "OK":
            found[host] = (recent, visit)
    return found, since


def sites(db: Session, team: Team, server_uuid: str) -> ProxySites:
    """The containers the proxy routes to on this server (over SSH, read-only), whether
    Traefik is serving each, and what their sites answer."""
    try:
        shell = _server_shell(db, team, server_uuid)
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    try:
        code, out = shell.run(_INSPECT, timeout=60)
        if code != 0:
            raise CoolifyError(
                f"Couldn't list the server's containers:\n{out[-500:]}",
                status.HTTP_502_BAD_GATEWAY,
            )
        containers, proxy_networks = _routed(out)
        wanted: dict[str, bool] = {}
        for c in containers:
            for s in c.sites:
                wanted[s.host] = wanted.get(s.host, False) or s.https
        hosts = list(wanted)
        answers = _check_sites(shell, wanted)
        history, log_since = _history(shell, hosts)
    finally:
        shell.close()
    for c in containers:
        c.sites = [answers.get(s.host, s) for s in c.sites]
        for s in c.sites:
            s.recent, s.last_ok = history.get(s.host, ([], None))
    return ProxySites(containers=containers, proxy_networks=proxy_networks, log_since=log_since)


class ProxyLogs(BaseModel):
    logs: str


def logs(db: Session, team: Team, server_uuid: str, lines: int = 200) -> ProxyLogs:
    """The proxy container's own log (over SSH, read-only): Traefik reports there why it
    can't route a site, e.g. a rule it doesn't accept."""
    try:
        shell = _server_shell(db, team, server_uuid)
    except ExternalServiceError as err:
        raise CoolifyError(str(err), status.HTTP_502_BAD_GATEWAY) from None
    try:
        code, out = shell.run(
            f"docker logs --tail {int(lines)} --timestamps {PROXY_CONTAINER} 2>&1", timeout=60
        )
    finally:
        shell.close()
    if code != 0:
        raise CoolifyError(
            f"Couldn't read the proxy's log:\n{out[-500:]}", status.HTTP_502_BAD_GATEWAY
        )
    return ProxyLogs(logs=out)
