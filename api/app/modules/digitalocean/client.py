"""Calls to the DigitalOcean API (https://docs.digitalocean.com/reference/api/).

Each team's Coolify runs on its own DigitalOcean droplet. This finds the droplets
so the workbench can work out each team's server address, and, only when a superuser
sets up a team's server (and confirms the monthly price), creates one. It never
changes or deletes droplets.
"""

from dataclasses import dataclass
from typing import Any

from app.core import http
from app.core.cache import TtlCache, token_key
from app.core.http import ExternalServiceError

API_URL = "https://api.digitalocean.com/v2"
MAX_PAGES = 10  # 200 droplets per page


@dataclass(frozen=True)
class Droplet:
    id: str
    name: str
    tags: list[str]
    # Public IPv4 address, or None while the droplet is still being set up.
    ip: str | None
    size: str = ""
    region: str = ""
    status: str = ""


def _droplet(raw: dict[str, Any]) -> Droplet:
    v4 = (raw.get("networks") or {}).get("v4") or []
    public = next((n["ip_address"] for n in v4 if n.get("type") == "public"), None)
    return Droplet(
        id=str(raw["id"]),
        name=str(raw.get("name", "")),
        tags=[str(t) for t in raw.get("tags") or []],
        ip=str(public) if public else None,
        size=str(raw.get("size_slug") or (raw.get("size") or {}).get("slug") or ""),
        region=str((raw.get("region") or {}).get("slug") or ""),
        status=str(raw.get("status") or ""),
    )


_droplets = TtlCache(60)


def list_droplets(token: str, *, fresh: bool = False) -> list[Droplet]:
    """Every droplet the token can see (kept for a minute unless ``fresh``)."""
    result: list[Droplet] = _droplets.get(
        token_key(token), lambda: _list_droplets(token), fresh=fresh
    )
    return result


def _list_droplets(token: str) -> list[Droplet]:
    droplets: list[Droplet] = []
    url: str | None = f"{API_URL}/droplets?per_page=200"
    for _ in range(MAX_PAGES):
        if url is None:
            break
        try:
            data = http.request_json("GET", url, headers={"Authorization": f"Bearer {token}"})
        except http.HttpError as err:
            if err.status == 0:
                raise ExternalServiceError(f"Couldn't reach DigitalOcean: {err.reason}") from None
            if err.status == 401:
                raise ExternalServiceError(
                    "DigitalOcean rejected your API token. Replace it with a valid one."
                ) from None
            if err.status == 403:
                raise ExternalServiceError(
                    "Your DigitalOcean token can't list droplets. Give it read access to "
                    "droplets (the droplet:read scope)."
                ) from None
            raise ExternalServiceError(
                f"DigitalOcean error ({err.status}): {err.detail()}"
            ) from None
        if not isinstance(data, dict):
            raise ExternalServiceError("DigitalOcean sent an unexpected response.")
        droplets += [_droplet(d) for d in data.get("droplets") or []]
        url = ((data.get("links") or {}).get("pages") or {}).get("next")
    return droplets


def _call(token: str, method: str, path: str, body: Any = None) -> Any:
    try:
        return http.request_json(
            method, f"{API_URL}{path}", headers={"Authorization": f"Bearer {token}"}, body=body
        )
    except http.HttpError as err:
        if err.status == 0:
            raise ExternalServiceError(f"Couldn't reach DigitalOcean: {err.reason}") from None
        if err.status == 401:
            raise ExternalServiceError(
                "DigitalOcean rejected your API token. Replace it with a valid one."
            ) from None
        if err.status == 403:
            raise ExternalServiceError(
                "Your DigitalOcean token isn't allowed to do that. To set up servers it needs "
                "droplet create and read, and ssh_key create and read (or full access)."
            ) from None
        raise ExternalServiceError(f"DigitalOcean error ({err.status}): {err.detail()}") from None


@dataclass(frozen=True)
class Size:
    slug: str
    vcpus: int
    memory_mb: int
    disk_gb: int
    price_monthly: float
    regions: list[str]

    @property
    def label(self) -> str:
        gb = self.memory_mb / 1024
        memory = f"{gb:g} GB" if gb >= 1 else f"{self.memory_mb} MB"
        return (
            f"{self.vcpus} vCPU · {memory} RAM · {self.disk_gb} GB disk · "
            f"${self.price_monthly:g}/month"
        )


def sizes(token: str) -> list[Size]:
    data = _call(token, "GET", "/sizes?per_page=200") or {}
    return [
        Size(
            slug=str(x["slug"]),
            vcpus=int(x.get("vcpus") or 0),
            memory_mb=int(x.get("memory") or 0),
            disk_gb=int(x.get("disk") or 0),
            price_monthly=float(x.get("price_monthly") or 0),
            regions=[str(r) for r in x.get("regions") or []],
        )
        for x in data.get("sizes") or []
        if isinstance(x, dict) and x.get("available", True) and x.get("slug")
    ]


def regions(token: str) -> list[tuple[str, str]]:
    """(slug, name) of the regions that can take new droplets."""
    data = _call(token, "GET", "/regions?per_page=200") or {}
    return [
        (str(r["slug"]), str(r.get("name") or r["slug"]))
        for r in data.get("regions") or []
        if isinstance(r, dict) and r.get("available") and r.get("slug")
    ]


def ssh_key_id(token: str, name: str, public_key: str, md5_fingerprint: str) -> int:
    """The account's SSH key with this fingerprint, adding the key if it isn't there."""
    data = _call(token, "GET", "/account/keys?per_page=200") or {}
    for key in data.get("ssh_keys") or []:
        if isinstance(key, dict) and key.get("fingerprint") == md5_fingerprint:
            return int(key["id"])
    added = _call(token, "POST", "/account/keys", {"name": name, "public_key": public_key}) or {}
    return int((added.get("ssh_key") or {})["id"])


def create_droplet(
    token: str, *, name: str, region: str, size: str, image: str, ssh_key: int, tags: list[str]
) -> Droplet:
    body = {
        "name": name,
        "region": region,
        "size": size,
        "image": image,
        "ssh_keys": [ssh_key],
        "tags": tags,
        "monitoring": True,
    }
    data = _call(token, "POST", "/droplets", body) or {}
    _droplets.clear()
    return _droplet(data["droplet"])


def get_droplet(token: str, droplet_id: str) -> Droplet:
    data = _call(token, "GET", f"/droplets/{droplet_id}") or {}
    return _droplet(data["droplet"])
