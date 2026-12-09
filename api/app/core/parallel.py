"""Running independent calls to outside services at the same time.

    from app.core.parallel import gather, settled

    team, servers = gather(lambda: client.team(), lambda: client.servers())

Calls run on a shared pool of worker threads, which keep their connections to each
service open between requests (see ``app.core.http``), so later calls skip the
connection setup too. Only pass calls that make HTTP requests: a database Session
must not be shared between threads (give a call its own ``SessionLocal()`` if it
needs one). A call made from inside a worker runs right there instead of waiting
for another worker, so nesting can't deadlock.
"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

_PREFIX = "outside-call"
_pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix=_PREFIX)


def _in_worker() -> bool:
    return threading.current_thread().name.startswith(_PREFIX)


def settled(*calls: Callable[[], Any]) -> list[Any]:
    """Run the calls at once; each result is its return value or the exception it raised."""

    def run(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except Exception as err:  # noqa: BLE001 - handed back to the caller to handle
            return err

    if len(calls) <= 1 or _in_worker():
        return [run(c) for c in calls]
    return [f.result() for f in [_pool.submit(run, c) for c in calls]]


def gather(*calls: Callable[[], Any]) -> list[Any]:
    """Run the calls at once and return their results; if any raised, raise the first."""
    results = settled(*calls)
    for r in results:
        if isinstance(r, Exception):
            raise r
    return results
