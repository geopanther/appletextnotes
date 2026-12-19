"""Content polling for local notes and periodic remote reconciliation."""

import hashlib
import sys
import time
from collections.abc import Callable

from appletextnotes.storage import Storage, StorageError

POLL_SECONDS = 2
REMOTE_SECONDS = 600
RETRY_SECONDS = 30


def snapshot(store: Storage) -> dict[str, bytes]:
    result = {}
    for name in store.discover():
        try:
            result[name] = hashlib.sha256(store.path(name).read_bytes()).digest()
        except FileNotFoundError:
            # Editors can replace or remove files between discovery and reading.
            continue
    return result


def watch(store: Storage, synchronize: Callable[[], int]) -> int:
    previous: dict[str, bytes] = {}
    remote_due = 0.0
    retry_due = float("inf")
    try:
        while True:
            try:
                current = snapshot(store)
            except OSError, StorageError:
                print("Unable to read notes; retrying shortly.", file=sys.stderr, flush=True)
                time.sleep(POLL_SECONDS)
                continue
            now = time.monotonic()
            if current != previous or now >= min(remote_due, retry_due):
                status = synchronize()
                # Save the pre-sync view so edits made during sync are seen next time.
                previous = current
                if now >= remote_due:
                    remote_due = now + REMOTE_SECONDS
                retry_due = now + RETRY_SECONDS if status not in (0, 3) else float("inf")
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        return 0
