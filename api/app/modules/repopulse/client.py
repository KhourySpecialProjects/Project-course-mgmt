"""Calls to RepoPulse's API (the course's repository-monitoring app).

RepoPulse has no long-lived API keys: you sign in with email and password and get
a bearer token valid for 24 hours. The workbench signs in with the user's saved
RepoPulse login when it needs to, keeps the token in memory for a while, and only
ever reads (collections and their repositories).
"""

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.core import http
from app.core.http import ExternalServiceError

# Sign in again well before RepoPulse's 24-hour tokens expire.
TOKEN_REUSE_SECONDS = 12 * 3600
_tokens: dict[tuple[str, str], tuple[float, str]] = {}
PAGE = 100
MAX_PAGES = 20


@dataclass(frozen=True)
class Collection:
    id: str
    name: str


@dataclass(frozen=True)
class Repo:
    id: str
    name: str
    github_url: str
    collection_id: str


def base_url(saved: str) -> str:
    """ "repopulse.example.edu/" -> "https://repopulse.example.edu"."""
    url = saved.strip().rstrip("/")
    if not urlsplit(url).scheme:
        url = f"https://{url}"
    return url.removesuffix("/api/v1")


def _error(base: str, err: http.HttpError) -> ExternalServiceError:
    if err.status == 0:
        return ExternalServiceError(f"Couldn't reach RepoPulse at {base}: {err.reason}")
    if err.status == 401:
        return ExternalServiceError(
            "RepoPulse didn't accept your email and password. Check your RepoPulse login "
            "in your API keys."
        )
    return ExternalServiceError(f"RepoPulse error ({err.status}): {err.detail()}")


def _login(base: str, email: str, password: str) -> str:
    try:
        data = http.request_json(
            "POST", f"{base}/api/v1/auth/login", body={"email": email, "password": password}
        )
    except http.HttpError as err:
        raise _error(base, err) from None
    token = data.get("access_token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise ExternalServiceError("RepoPulse didn't return a sign-in token.")
    return token


class RepoPulseClient:
    def __init__(self, saved_url: str, email: str, password: str) -> None:
        self.base = base_url(saved_url)
        self._email = email
        self._password = password

    def _token(self, *, fresh: bool = False) -> str:
        key = (self.base, self._email.lower())
        cached = _tokens.get(key)
        if cached and not fresh and time.monotonic() - cached[0] < TOKEN_REUSE_SECONDS:
            return cached[1]
        token = _login(self.base, self._email, self._password)
        _tokens[key] = (time.monotonic(), token)
        return token

    def _get(self, path: str) -> Any:
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self._token(fresh=attempt == 2)}"}
            try:
                return http.request_json("GET", f"{self.base}/api/v1{path}", headers=headers)
            except http.HttpError as err:
                if err.status == 401 and attempt == 1:
                    continue  # the saved token expired: sign in again and retry once
                raise _error(self.base, err) from None
        return None

    def _pages(self, path: str) -> list[dict[str, Any]]:
        """Every item of a paginated list ({"items": [...]} or a plain list)."""
        items: list[dict[str, Any]] = []
        sep = "&" if "?" in path else "?"
        for page in range(MAX_PAGES):
            data = self._get(f"{path}{sep}limit={PAGE}&offset={page * PAGE}")
            batch = data.get("items", []) if isinstance(data, dict) else data
            batch = [b for b in batch or [] if isinstance(b, dict)]
            items += batch
            if len(batch) < PAGE:
                break
        return items

    def collections(self) -> list[Collection]:
        return [
            Collection(id=str(c.get("id")), name=str(c.get("name", "")))
            for c in self._pages("/collections")
        ]

    def repos(self, collection_id: str) -> list[Repo]:
        return [
            Repo(
                id=str(r.get("id")),
                name=str(r.get("name", "")),
                github_url=str(r.get("github_url", "")),
                collection_id=collection_id,
            )
            for r in self._pages(f"/collections/{collection_id}/repos")
        ]

    def all_repos(self) -> list[Repo]:
        return [r for c in self.collections() for r in self.repos(c.id)]

    def repo_page(self, repo: Repo) -> str:
        return f"{self.base}/repos/{repo.id}"

    def collection_page(self, collection: Collection) -> str:
        return f"{self.base}/collections/{collection.id}"


def github_full_name(url: str) -> str:
    """ "https://github.com/Org/Repo.git" -> "org/repo" (lower case), else ""."""
    v = url.strip().removesuffix("/").removesuffix(".git")
    if "github.com" in v:
        v = v.split("github.com", 1)[1].lstrip(":/")
    parts = v.split("/")
    return "/".join(parts[:2]).lower() if len(parts) >= 2 else ""
