"""A small in-memory cache for lists that outside services are slow to give.

    _repos = TtlCache(60)
    repos = _repos.get((token_key(token), org), lambda: fetch_repos(token, org))

Used for things read over and over in a short time (the Add team form searches every
service as the name is typed), never for anything a change depends on: whatever
makes something in a service clears that service's cache, and callers that must see
the latest pass ``fresh=True``.
"""

import hashlib
import threading
import time
from collections.abc import Callable, Hashable
from typing import Any


def token_key(token: str) -> str:
    """A cache key for a token that doesn't keep the token itself around."""
    return hashlib.sha256(token.encode()).hexdigest()[:16]


_all: list["TtlCache"] = []


def clear_all() -> None:
    """Empty every cache (tests do this before each test)."""
    for cache in _all:
        cache.clear()


class TtlCache:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._items: dict[Hashable, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        _all.append(self)

    def get(self, key: Hashable, load: Callable[[], Any], *, fresh: bool = False) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._items.get(key)
        if hit is not None and not fresh and now - hit[0] < self.seconds:
            return hit[1]
        value = load()
        with self._lock:
            self._items[key] = (time.monotonic(), value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
