"""Calls to DreamHost's API (https://help.dreamhost.com/hc/en-us/articles/217560167).

The course domain's DNS is hosted at DreamHost. Its API takes the key and a command
as query parameters and answers {"result": "success" | "error", "data": ...}.
Records can't be edited in place, only added and removed.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from app.core import http
from app.core.http import ExternalServiceError

API_URL = "https://api.dreamhost.com/"

_ERRORS = {
    "invalid_api_key": (
        "DreamHost rejected the API key. Check the DreamHost API key in System settings."
    ),
    "no_such_zone": "DreamHost doesn't host that domain's DNS.",
    "record_already_exists_not_editable": (
        "That record already exists and DreamHost won't let it be changed."
    ),
    "record_already_exists_remove_first": (
        "A record with that name already exists. Remove it first."
    ),
    "CNAME_already_on_record": (
        "That name already has a CNAME record, so nothing else can be added to it."
    ),
    "CNAME_must_be_only_record": "A CNAME has to be the only record for its name.",
    "no_such_record": "There's no record like that.",
    "slow_down_bucko": "DreamHost asked to slow down. Try again in a minute.",
}


@dataclass(frozen=True)
class Record:
    record: str  # full name, e.g. "app.cs4535.cloud"
    zone: str
    type: str
    value: str
    editable: bool
    comment: str = ""


def _call(api_key: str, cmd: str, **params: str) -> Any:
    query = urlencode({"key": api_key, "cmd": cmd, "format": "json", **params})
    try:
        data = http.request_json("GET", f"{API_URL}?{query}", timeout=30)
    except http.HttpError as err:
        if err.status == 0:
            raise ExternalServiceError(f"Couldn't reach DreamHost: {err.reason}") from None
        raise ExternalServiceError(f"DreamHost error ({err.status})") from None
    if not isinstance(data, dict):
        raise ExternalServiceError("DreamHost sent an unexpected response.")
    if data.get("result") != "success":
        code = str(data.get("data") or data.get("reason") or "unknown error")
        if "key" in code.lower() and "invalid" in code.lower():
            code = "invalid_api_key"
        raise ExternalServiceError(_ERRORS.get(code, f"DreamHost error: {code}"))
    return data.get("data")


def list_records(api_key: str, zone: str) -> list[Record]:
    """Every DNS record in ``zone`` (DreamHost lists all of the account's zones)."""
    out = []
    for r in _call(api_key, "dns-list_records") or []:
        if not isinstance(r, dict) or str(r.get("zone", "")).lower() != zone.lower():
            continue
        out.append(
            Record(
                record=str(r.get("record", "")),
                zone=str(r.get("zone", "")),
                type=str(r.get("type", "")),
                value=str(r.get("value", "")),
                editable=str(r.get("editable", "0")) == "1",
                comment=str(r.get("comment", "")),
            )
        )
    return sorted(out, key=lambda r: (r.record, r.type, r.value))


def add_record(api_key: str, record: str, type_: str, value: str, comment: str = "") -> None:
    _call(api_key, "dns-add_record", record=record, type=type_, value=value, comment=comment)


def remove_record(api_key: str, record: str, type_: str, value: str) -> None:
    _call(api_key, "dns-remove_record", record=record, type=type_, value=value)
