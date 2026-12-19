"""One-shot unattended sync for launchd filesystem triggers."""

import hashlib
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from appletextnotes.storage import Storage, StorageError


class Checkpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    notes: dict[str, str] = Field(default_factory=dict)


def snapshot(store: Storage) -> dict[str, str]:
    result = {}
    for name in store.discover():
        try:
            result[name] = hashlib.sha256(store.path(name).read_bytes()).hexdigest()
        except FileNotFoundError:
            # Editors can replace or remove files between discovery and reading.
            continue
    return result


def run_once(store: Storage, synchronize: Callable[[], int]) -> int:
    checkpoint_path = store.meta / "agent-checkpoint.json"
    if checkpoint_path.is_symlink():
        raise StorageError("agent checkpoint symlinks are not allowed")
    try:
        previous = Checkpoint.model_validate_json(checkpoint_path.read_bytes())
    except FileNotFoundError, ValidationError:
        # This is only an optimization cache, never synchronization state.
        previous = None
    current = snapshot(store)
    if previous is not None and current == previous.notes:
        return 0
    status = synchronize()
    if status in (0, 3):
        checkpoint = Checkpoint(
            # Retain the pre-sync view so edits made during sync remain detectable.
            notes=current,
        )
        store._atomic(checkpoint_path, checkpoint.model_dump_json(indent=2) + "\n")
    return status
