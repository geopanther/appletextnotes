"""Identity decisions preserve unrelated notes and survive interrupted operations."""

import pytest

from appletextnotes.engine import SyncEngine, SyncError
from appletextnotes.models import PendingOperation
from appletextnotes.settings import Settings
from appletextnotes.storage import Storage
from appletextnotes.text import encode_note
from tests.mock_server import MockServer


@pytest.fixture
def workspace(tmp_path):
    server = MockServer()
    store = Storage(tmp_path)
    settings = Settings(
        imap_server="test", imap_username="user", imap_password="secret", _env_file=None
    )
    engine = SyncEngine(store, server.client(), settings)
    engine.initialize()
    uid = server.add(encode_note("Bike24\nletter"))
    engine.sync()
    note = next(iter(store.load().notes.values()))
    original = server.boxes["Notes"].pop(uid)[0]
    server.add(encode_note("todos\nItem24", apple_uuid="todos-uuid"))
    server.add(encode_note("todos\nItem24\nmore", apple_uuid="todos-uuid"))
    assert engine.sync().conflicts == 1
    return server, store, engine, note, original


def test_unrelated_candidates_are_excluded_and_old_conflicts_refreshed(workspace):
    server, store, engine, note, _ = workspace
    assert store.load().notes[note.local_id].conflict.candidates == []
    state = store.load()
    state.notes[note.local_id].conflict.candidates = list(engine._inventory().values())
    store.save(state)
    before = store.state_path.read_bytes()
    engine.sync(dry_run=True)
    assert store.state_path.read_bytes() == before
    engine.sync()
    assert store.load().notes[note.local_id].conflict.candidates == []
    server.boxes["Notes"].clear()
    engine.sync()
    assert store.load().notes[note.local_id].conflict.candidates == []
    assert store.read(note.path) == "Bike24\nletter"


def test_returning_remote_identity_clears_old_conflict(workspace):
    server, store, engine, note, original = workspace
    restored = server.add(original)
    assert engine.sync().conflicts == 0
    current = store.load().notes[note.local_id]
    assert current.uid == restored
    assert current.conflict is None
    assert store.read(note.path) == "Bike24\nletter"


@pytest.mark.parametrize("choice", ["keep_local", "accept_remote_deletion"])
def test_identity_decisions_leave_unrelated_remote_notes_unchanged(workspace, choice):
    server, store, engine, note, _ = workspace
    store.write(note.path, "Bike24\nlatest local edit")
    before = server.client().inventory()
    engine.resolve(note.path, **{choice: True})
    current = store.load().notes[note.local_id]
    after = server.client().inventory()
    assert current.conflict is None
    assert not store.load().pending
    assert all(after[uid] == raw for uid, raw in before.items())
    if choice == "keep_local":
        assert store.read(note.path) == "Bike24\nlatest local edit"
        assert current.base_text == "Bike24\nlatest local edit"
        assert current.apple_uuid != note.apple_uuid
        assert len(after) == len(before) + 1
    else:
        assert current.deleted
        assert store.read(note.path) is None
        assert after == before
    assert engine.sync().conflicts == 0


@pytest.mark.parametrize("choice", ["keep_local", "accept_remote_deletion"])
def test_identity_decision_refuses_a_returning_counterpart(workspace, choice):
    server, store, engine, note, original = workspace
    server.add(original)
    before = server.client().inventory()
    with pytest.raises(SyncError, match="run sync"):
        engine.resolve(note.path, **{choice: True})
    assert store.read(note.path) == "Bike24\nletter"
    assert server.client().inventory() == before


@pytest.mark.parametrize("changed_side", ["local", "remote"])
def test_explicit_deletion_rechecks_versions_before_removing_file(workspace, changed_side):
    server, store, engine, note, original = workspace

    def change():
        if changed_side == "local":
            store.write(note.path, "Concurrent edit")
        else:
            server.add(original)

    server.schedule("inventory", server.counts["inventory"] + 2, change)
    with pytest.raises(SyncError):
        engine.resolve(note.path, accept_remote_deletion=True)
    assert store.read(note.path) == (
        "Concurrent edit" if changed_side == "local" else "Bike24\nletter"
    )
    assert store.load().pending


@pytest.mark.parametrize("choice", ["keep_local", "accept_remote_deletion"])
def test_explicit_choice_recovers_after_interruption_and_mailbox_reset(
    workspace, monkeypatch, choice
):
    server, store, engine, note, _ = workspace
    save = store.save

    def interrupt(state):
        save(state)
        if state.pending:
            raise KeyboardInterrupt("interrupted after saving intent")

    monkeypatch.setattr(store, "save", interrupt)
    with pytest.raises(KeyboardInterrupt):
        engine.resolve(note.path, **{choice: True})
    monkeypatch.setattr(store, "save", save)
    server.reset()
    assert engine.sync().conflicts == 0
    current = store.load().notes[note.local_id]
    assert not store.load().pending
    assert current.conflict is None
    assert current.deleted is (choice == "accept_remote_deletion")
    assert store.read(note.path) == ("Bike24\nletter" if choice == "keep_local" else None)
    texts = [remote.text for remote in engine._inventory().values()]
    assert "todos\nItem24" in texts
    assert "todos\nItem24\nmore" in texts


def test_identity_choices_handle_missing_file_and_reject_both_choices(workspace):
    server, store, engine, note, _ = workspace
    store.remove(note.path)
    with pytest.raises(SyncError, match="choose only one"):
        engine.resolve(note.path, keep_local=True, accept_remote_deletion=True)
    with pytest.raises(SyncError, match="save the file"):
        engine.resolve(note.path, keep_local=True)
    before = server.client().inventory()
    engine.resolve(note.path, accept_remote_deletion=True)
    assert server.client().inventory() == before
    assert store.load().notes[note.local_id].deleted


@pytest.mark.parametrize("choice", ["keep_local", "accept_remote_deletion"])
def test_identity_options_do_not_override_text_conflicts(workspace, choice):
    server, store, engine, note, original = workspace
    server.boxes["Notes"].clear()
    uid = server.add(original)
    engine.sync()
    store.write(note.path, "Bike24\nlocal")
    server.boxes["Notes"][uid][0] = encode_note("Bike24\nremote")
    engine.sync()
    with pytest.raises(SyncError, match="require an identity conflict"):
        engine.resolve(note.path, **{choice: True})
    assert store.load().notes[note.local_id].conflict.kind == "text"


def test_unrelated_remote_observations_roundtrip_and_validate():
    from pydantic import ValidationError

    values = dict(
        operation_id="op",
        note_id="note",
        action="delete_local",
        uidvalidity=1,
        unrelated_remote=[dict(uid=3, text="other")],
    )
    pending = PendingOperation(**values)
    assert PendingOperation.model_validate_json(pending.model_dump_json()) == pending
    with pytest.raises(ValidationError):
        PendingOperation(**(values | dict(action="download", text="new")))
    with pytest.raises(ValidationError):
        PendingOperation(**(values | dict(old_uid=2, remote_before=dict(uid=2, text="old"))))


def test_duplicate_remote_import_detects_a_new_version_during_download(tmp_path):
    server = MockServer()
    store = Storage(tmp_path)
    engine = SyncEngine(
        store,
        server.client(),
        Settings(imap_server="test", imap_username="user", imap_password="secret", _env_file=None),
    )
    engine.initialize()
    server.add(encode_note("todos\nfirst", apple_uuid="shared"))
    server.add(encode_note("todos\nsecond", apple_uuid="shared"))
    server.schedule(
        "inventory",
        server.counts["inventory"] + 2,
        lambda: server.add(encode_note("todos\nconcurrent third", apple_uuid="shared")),
    )
    with pytest.raises(SyncError, match="multiple remote versions"):
        engine.sync()
    assert store.load().pending
    assert len(server.client().inventory()) == 3


def test_observed_peer_versions_only_apply_to_downloads():
    from pydantic import ValidationError

    values = dict(
        operation_id="op",
        note_id="note",
        action="download",
        uidvalidity=1,
        text="first",
        old_uid=2,
        remote_before=dict(uid=2, text="first", apple_uuid="shared"),
        observed_peers=[dict(uid=3, text="second", apple_uuid="shared")],
    )
    pending = PendingOperation(**values)
    assert PendingOperation.model_validate_json(pending.model_dump_json()) == pending
    for overrides in [
        dict(action="delete_remote"),
        dict(remote_before=None),
        dict(observed_peers=[dict(uid=3, text="other", apple_uuid="other")]),
        dict(observed_peers=[dict(uid=2, text="first", apple_uuid="shared")]),
    ]:
        with pytest.raises(ValidationError):
            PendingOperation(**(values | overrides))
