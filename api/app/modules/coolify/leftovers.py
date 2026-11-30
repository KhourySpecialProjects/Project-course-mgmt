"""Finding and removing leftovers on a team server (over SSH, with Coolify's key).

``scan`` only reads. It lists what's taking space or clutter: Docker networks no
container uses, stopped containers and compose stacks that aren't Coolify apps, unused
volumes, and anything Dokploy left behind (its containers, swarm services, networks,
volumes, and /etc/dokploy). Each item says whether removing it is suggested: anything
belonging to a Coolify app or service that still exists never is, and volumes (which
hold data) never are either.

``remove`` deletes only items picked from a fresh scan, so it can't be pointed at
anything the scan didn't find.
"""

import json
import re
import shlex
from collections.abc import Callable
from typing import Any

from app.core.http import ExternalServiceError
from app.modules.coolify.ssh import Shell

DEFAULT_NETWORKS = {"bridge", "host", "none", "coolify", "ingress", "docker_gwbridge"}
# Images the workbench itself downloads (for container scans); fetched again when needed.
WORKBENCH_IMAGES = {"anchore/grype"}
_COOLIFY_UUID = re.compile(r"^[a-z0-9]{24}$")


def _json_lines(out: str) -> list[dict[str, Any]]:
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def _labels(raw: str) -> dict[str, str]:
    out = {}
    for part in (raw or "").split(","):
        key, _, value = part.partition("=")
        if key:
            out[key.strip()] = value.strip()
    return out


def scan(shell: Shell, log: Callable[[str], None], coolify_uuids: set[str]) -> dict[str, Any]:
    """Everything that looks left over. ``coolify_uuids``: the team's resources in Coolify."""

    def belongs_to_coolify(text: str) -> bool:
        return any(u and u in text for u in coolify_uuids)

    items: list[dict[str, Any]] = []
    code, out = shell.run("docker ps -a --format '{{json .}}'", timeout=60)
    if code != 0:
        raise ExternalServiceError(f"Couldn't list the server's containers:\n{out[-800:]}")
    containers = _json_lines(out)
    stopped = [
        c for c in containers if str(c.get("State", "")).lower() in ("exited", "created", "dead")
    ]
    for c in stopped:
        name = str(c.get("Names", ""))
        labels = _labels(str(c.get("Labels", "")))
        dokploy = "dokploy" in name.lower() or "dokploy" in str(c.get("Image", "")).lower()
        coolify = labels.get("coolify.managed") == "true" or belongs_to_coolify(name)
        items.append(
            {
                "kind": "container",
                "id": name,
                "detail": f"{c.get('Image', '')} · {c.get('Status', '')}"
                + (
                    f" · stack {labels['com.docker.compose.project']}"
                    if labels.get("com.docker.compose.project")
                    else ""
                ),
                "group": "Dokploy" if dokploy else "Stopped containers",
                "suggested": dokploy or not coolify,
                "note": "Part of a Coolify app or service that still exists"
                if coolify and not dokploy
                else "",
            }
        )
    log(f"{len(stopped)} stopped container(s).")

    code, out = shell.run("docker network ls --format '{{json .}}'", timeout=60)
    networks = _json_lines(out) if code == 0 else []
    unused = 0
    for n in networks:
        name = str(n.get("Name", ""))
        if name in DEFAULT_NETWORKS:
            continue
        code, count = shell.run(
            f"docker network inspect {shlex.quote(name)} --format '{{{{len .Containers}}}}'", 30
        )
        if code != 0 or count.strip() != "0":
            continue
        unused += 1
        dokploy = "dokploy" in name.lower()
        coolify = belongs_to_coolify(name)
        items.append(
            {
                "kind": "network",
                "id": name,
                "detail": f"{n.get('Driver', '')} network, no containers",
                "group": "Dokploy" if dokploy else "Unused networks",
                "suggested": dokploy or not coolify,
                "note": "Belongs to a stopped Coolify app or service" if coolify else "",
            }
        )
    log(f"{unused} unused network(s).")

    code, out = shell.run("docker volume ls -q --filter dangling=true", timeout=60)
    volumes = [v.strip() for v in out.splitlines() if v.strip()] if code == 0 else []
    for v in volumes:
        dokploy = "dokploy" in v.lower()
        items.append(
            {
                "kind": "volume",
                "id": v,
                "detail": "Not used by any container (may still hold data)",
                "group": "Dokploy" if dokploy else "Unused volumes",
                "suggested": False,
                "note": "Belongs to a Coolify resource that still exists"
                if belongs_to_coolify(v)
                else "",
            }
        )
    log(f"{len(volumes)} unused volume(s).")

    code, out = shell.run("docker info --format '{{.Swarm.LocalNodeState}}'", timeout=30)
    swarm = code == 0 and out.strip() == "active"
    if swarm:
        code, out = shell.run("docker service ls --format '{{json .}}'", timeout=60)
        for s in _json_lines(out) if code == 0 else []:
            name = str(s.get("Name", ""))
            if "dokploy" in name.lower():
                items.append(
                    {
                        "kind": "service",
                        "id": name,
                        "detail": f"Swarm service · {s.get('Image', '')} · {s.get('Replicas', '')}",
                        "group": "Dokploy",
                        "suggested": True,
                        "note": "",
                    }
                )
    code, out = shell.run("test -d /etc/dokploy && du -sh /etc/dokploy | cut -f1", timeout=30)
    if code == 0 and out.strip():
        items.append(
            {
                "kind": "path",
                "id": "/etc/dokploy",
                "detail": f"Dokploy's files ({out.strip()})",
                "group": "Dokploy",
                "suggested": True,
                "note": "",
            }
        )
    items += _unused_images(shell, log, coolify_uuids)
    code, out = shell.run("docker system df --format '{{json .}}'", timeout=60)
    disk = (
        [
            {
                "type": r.get("Type", ""),
                "size": r.get("Size", ""),
                "reclaimable": r.get("Reclaimable", ""),
            }
            for r in _json_lines(out)
        ]
        if code == 0
        else []
    )
    notes = []
    if swarm:
        notes.append(
            "Docker swarm mode is on (Dokploy turns it on). Coolify doesn't need it; if nothing "
            "else uses it, an administrator can turn it off with: docker swarm leave --force"
        )
    return {"items": items, "disk": disk, "notes": notes}


def _unused_images(
    shell: Shell, log: Callable[[str], None], coolify_uuids: set[str]
) -> list[dict[str, Any]]:
    """Images no container uses. Suggested: the scanner's, and those of Coolify apps that
    no longer exist. Never: images Coolify keeps to roll back an app that still exists."""
    code, out = shell.run(
        "docker ps -aq | xargs -r docker inspect --format '{{.Image}}'", timeout=60
    )
    used = {line.strip().removeprefix("sha256:") for line in out.splitlines() if line.strip()}
    code, out = shell.run("docker images --format '{{json .}}'", timeout=60)
    items = []
    for image in _json_lines(out) if code == 0 else []:
        short = str(image.get("ID", "")).removeprefix("sha256:")
        if not short or any(u.startswith(short) for u in used):
            continue
        repo, tag = str(image.get("Repository", "")), str(image.get("Tag", ""))
        ref = f"{repo}:{tag}" if repo != "<none>" and tag != "<none>" else short
        app = repo.split("_", 1)[0]
        detail = f"{image.get('Size', '')} · made {image.get('CreatedSince', '')}"
        if repo in WORKBENCH_IMAGES:
            group, suggested, note = (
                "Unused images",
                True,
                "The container scanner (downloaded again when needed)",
            )
        elif _COOLIFY_UUID.match(app) and app not in coolify_uuids:
            group, suggested, note = (
                "Unused images",
                True,
                "From a Coolify app that no longer exists",
            )
        elif _COOLIFY_UUID.match(app):
            group, suggested, note = "Unused images", False, "Kept by Coolify to roll back an app"
        else:
            group, suggested, note = "Unused images", False, ""
        items.append(
            {
                "kind": "image",
                "id": ref,
                "detail": detail,
                "group": group,
                "suggested": suggested,
                "note": note,
            }
        )
    log(f"{len(items)} unused image(s).")
    return items


_REMOVE = {
    "container": "docker rm {}",
    "image": "docker rmi {}",
    "network": "docker network rm {}",
    "volume": "docker volume rm {}",
    "service": "docker service rm {}",
    "path": "rm -rf {}",
}


def remove(
    shell: Shell,
    log: Callable[[str], None],
    picked: list[dict[str, str]],
    coolify_uuids: set[str],
) -> dict[str, Any]:
    """Remove the picked items, each only if a fresh scan still finds it."""
    found = {(i["kind"], i["id"]) for i in scan(shell, lambda _: None, coolify_uuids)["items"]}
    removed, skipped = [], []
    for item in picked:
        key = (item.get("kind", ""), item.get("id", ""))
        if key not in found or key[0] not in _REMOVE:
            skipped.append(
                {"kind": key[0], "id": key[1], "why": "No longer there (or not a leftover)"}
            )
            continue
        if key == ("path", "/etc/dokploy") or key[0] != "path":
            code, out = shell.run(_REMOVE[key[0]].format(shlex.quote(key[1])), timeout=120)
        else:
            code, out = 1, "only /etc/dokploy can be removed"
        if code == 0:
            log(f"Removed {key[0]} {key[1]}.")
            removed.append({"kind": key[0], "id": key[1]})
        else:
            log(f"Couldn't remove {key[0]} {key[1]}: {out.strip()[-300:]}")
            skipped.append({"kind": key[0], "id": key[1], "why": out.strip()[-300:]})
    return {"removed": removed, "skipped": skipped}
