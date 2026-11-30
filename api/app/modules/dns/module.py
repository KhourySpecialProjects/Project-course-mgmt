"""DNS tool module: list, add, and remove the course domain's DNS records (DreamHost).

Other features call ``ensure_address`` to point a new app's domain or a new server's
name at its server, so DNS needs no extra step. That only ever adds a record for a
name that has none; it never changes or removes one.
"""

from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.auth.dependencies import CurrentSuperuser, CurrentUser, require_user
from app.core.db import DbSession
from app.core.http import ExternalServiceError
from app.credentials.service import get_system_credential
from app.credentials.spec import CredentialScope, CredentialSpec
from app.modules.base import ToolModule, ToolStatus, status_for
from app.modules.dns import client

router = APIRouter(dependencies=[Depends(require_user)])

RecordType = Literal["A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA"]


class RecordRead(BaseModel):
    record: str
    type: str
    value: str
    editable: bool
    comment: str = ""


class RecordWrite(BaseModel):
    # "app" or "app.cs4535.cloud"; "@" (or empty) for the domain itself.
    name: str = Field(default="", max_length=253)
    type: RecordType = "A"
    value: str = Field(min_length=1, max_length=1000)

    @field_validator("name", "value")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class Records(BaseModel):
    zone: str
    records: list[RecordRead]


@router.get("/status", response_model=ToolStatus)
def tool_status(user: CurrentUser, db: DbSession) -> ToolStatus:
    """Report whether DNS is set up."""
    return status_for(module, db, user)


def _settings(db: Session) -> tuple[str, str]:
    api_key = get_system_credential(db, "dreamhost_api_key")
    zone = get_system_credential(db, "dns_zone")
    if api_key is None or zone is None:
        raise ExternalServiceError("DNS isn't set up yet.")
    return api_key, zone.strip().strip(".").lower()


def full_name(name: str, zone: str) -> str:
    """ "app" -> "app.cs4535.cloud"; "@" or "" -> the zone; full names stay as they are."""
    n = name.strip().strip(".").lower()
    if n in ("", "@"):
        return zone
    return n if n == zone or n.endswith(f".{zone}") else f"{n}.{zone}"


def is_configured(db: Session) -> bool:
    return (
        get_system_credential(db, "dreamhost_api_key") is not None
        and get_system_credential(db, "dns_zone") is not None
    )


def host_of(host_or_url: str) -> str:
    """ "https://a.b.c/x" or "a.b.c" -> "a.b.c" (lower case), else ""."""
    v = host_or_url.strip().split(",")[0].strip()
    return (urlsplit(v if "://" in v else f"https://{v}").hostname or "").lower()


def ensure_address(db: Session, host_or_url: str, ip: str) -> str | None:
    """Point a name in the course domain at ``ip`` (an A record), if it has no record yet.

    Returns a note for the user, or None if DNS isn't set up or the name isn't in the
    course domain. Never changes an existing record.
    """
    if not is_configured(db) or not ip:
        return None
    host = host_of(host_or_url)
    try:
        api_key, zone = _settings(db)
        if not host or not (host == zone or host.endswith(f".{zone}")):
            return None
        existing = [r for r in client.list_records(api_key, zone) if r.record == host]
        if any(r.type == "A" and r.value == ip for r in existing):
            return f"DNS already points {host} to {ip}."
        if existing:
            have = ", ".join(f"{r.type} {r.value}" for r in existing)
            return f"DNS: {host} already has a record ({have}), so it was left alone."
        client.add_record(api_key, host, "A", ip, "Added by Course Workbench")
    except ExternalServiceError as err:
        return f"DNS: couldn't add {host}: {err}"
    return f"Added DNS: {host} → {ip} (it can take a few minutes to work)."


@router.get("/records", response_model=Records)
def list_records(db: DbSession) -> Records:
    """The course domain's records."""
    try:
        api_key, zone = _settings(db)
        records = client.list_records(api_key, zone)
    except ExternalServiceError as err:
        raise HTTPException(status_code=502, detail=str(err)) from None
    return Records(
        zone=zone,
        records=[
            RecordRead(
                record=r.record, type=r.type, value=r.value, editable=r.editable, comment=r.comment
            )
            for r in records
        ],
    )


@router.post("/records", response_model=Records, status_code=status.HTTP_201_CREATED)
def add_record(body: RecordWrite, user: CurrentSuperuser, db: DbSession) -> Records:
    """Add a record (superusers). DreamHost can't edit records: remove and add instead."""
    try:
        api_key, zone = _settings(db)
        client.add_record(api_key, full_name(body.name, zone), body.type, body.value)
    except ExternalServiceError as err:
        raise HTTPException(status_code=502, detail=str(err)) from None
    return list_records(db)


@router.post("/records/remove", response_model=Records)
def remove_record(body: RecordWrite, user: CurrentSuperuser, db: DbSession) -> Records:
    """Remove one record (superusers), matched exactly by name, type, and value."""
    try:
        api_key, zone = _settings(db)
        client.remove_record(api_key, full_name(body.name, zone), body.type, body.value)
    except ExternalServiceError as err:
        raise HTTPException(status_code=502, detail=str(err)) from None
    return list_records(db)


module = ToolModule(
    id="dns",
    name="DNS",
    description="The course domain's DNS records: point names at team servers and apps.",
    router=router,
    credentials=[
        CredentialSpec(
            key="dreamhost_api_key",
            label="DreamHost API key",
            description=(
                "The course domain's DNS is hosted at DreamHost. Create a key at "
                "panel.dreamhost.com → Advanced → API, allowing dns-list_records, "
                "dns-add_record, and dns-remove_record."
            ),
            scope=CredentialScope.SYSTEM,
            help_url="https://panel.dreamhost.com/?tree=home.api",
        ),
        CredentialSpec(
            key="dns_zone",
            label="Course domain",
            description="The domain whose DNS the workbench manages, e.g. cs4535.cloud.",
            scope=CredentialScope.SYSTEM,
            placeholder="cs4535.cloud",
        ),
    ],
)
