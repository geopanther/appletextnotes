"""Printed commands can be copied safely, including for previously recorded conflicts."""

import json
import shlex

import pytest

from appletextnotes.cli import main
from appletextnotes.storage import Storage
from appletextnotes.text import encode_note
from tests.mock_server import MockServer


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    server = MockServer()
    for key, value in [("SERVER", "test"), ("USERNAME", "user"), ("PASSWORD", "secret")]:
        monkeypatch.setenv(f"APPLETEXTNOTES_IMAP_{key}", value)
    monkeypatch.setattr(
        "appletextnotes.cli.IMAPTransport.connect", lambda settings: server.client()
    )
    root = tmp_path / "My notes"
    root.mkdir()
    args = ["--workspace", str(root)]
    assert main([*args, "init"]) == 0
    return Storage(root), server, args


def printed_commands(output):
    return [shlex.split(line) for line in output.splitlines() if line.startswith("appletextnotes ")]


@pytest.mark.parametrize("repeat_command", ["sync", "pull", "push"])
@pytest.mark.parametrize("use_env_file", [False, True])
def test_printed_commands_resolve_new_and_existing_conflicts(
    workspace, tmp_path, monkeypatch, capsys, repeat_command, use_env_file
):
    store, server, args = workspace
    expected_args = args.copy()
    if use_env_file:
        dotenv = tmp_path / "custom settings.env"
        dotenv.write_text(
            "APPLETEXTNOTES_IMAP_SERVER=test\n"
            "APPLETEXTNOTES_IMAP_USERNAME=user\n"
            "APPLETEXTNOTES_IMAP_PASSWORD=secret\n"
        )
        for key in ["SERVER", "USERNAME", "PASSWORD"]:
            monkeypatch.delenv(f"APPLETEXTNOTES_IMAP_{key}")
        args.extend(["--env-file", dotenv.name])
        expected_args.extend(["--env-file", str(dotenv)])
    paths = ["-Bob's $(echo nope); note.txt", "deleted.txt"]
    for path in paths:
        store.write(path, "Title\nbase\n")
    assert main([*args, "sync"]) == 0
    for note in store.load().notes.values():
        server.boxes["Notes"][note.uid][0] = encode_note("Title\nremote\n")
    store.write(paths[0], "Title\nlocal\n")
    store.remove(paths[1])
    capsys.readouterr()
    for command in ["sync", repeat_command]:
        assert main([*args, command]) == 3
        output = capsys.readouterr()
        assert json.loads(output.out)["conflicts"] == 2
        commands = printed_commands(output.err)
        assert {cmd[-1] for cmd in commands} == set(paths)
        assert all(cmd[1:-1] == [*expected_args, "resolve", "--"] for cmd in commands)
        assert "secret" not in output.out + output.err
    for cmd in commands:
        store.write(cmd[-1], "Title\nresolved\n")
        assert main(cmd[1:]) in {0, 3}
    assert all(note.conflict is None for note in store.load().notes.values())


@pytest.mark.parametrize("choice", ["--keep-local", "--accept-remote-deletion"])
@pytest.mark.parametrize("local_executable", [False, True])
def test_identity_conflicts_print_executable_choices(
    workspace, capsys, choice, local_executable, tmp_path, monkeypatch
):
    store, server, args = workspace
    executable = "appletextnotes"
    if local_executable:
        binary = tmp_path / "Installed CLI" / "appletextnotes"
        binary.parent.mkdir()
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        executable = str(binary)
        monkeypatch.setattr("appletextnotes.cli.sys.argv", [executable, "sync"])
    path = "-Bike24's letter.txt"
    store.write(path, "Bike24\nletter")
    assert main([*args, "sync"]) == 0
    note = next(iter(store.load().notes.values()))
    del server.boxes["Notes"][note.uid]
    server.add(encode_note("todos\nItem24"))
    capsys.readouterr()
    assert main([*args, "sync"]) == 3
    output = capsys.readouterr()
    assert "No remote counterpart" in output.err
    assert "Item24" not in output.err
    assert "--remote-uid" not in output.err
    commands = [
        shlex.split(line)
        for line in output.err.splitlines()
        if line.startswith(shlex.quote(executable) + " ")
    ]
    assert commands == [
        [executable, *args, "resolve", flag, "--", path]
        for flag in ["--keep-local", "--accept-remote-deletion"]
    ]
    assert main([*args, "resolve", "--", path]) == 2
    error = capsys.readouterr().err
    assert "--keep-local" in error
    assert "--accept-remote-deletion" in error
    assert main(next(cmd[1:] for cmd in commands if choice in cmd)) == 0
    assert store.load().notes[note.local_id].conflict is None
    assert (store.read(path) is None) is (choice == "--accept-remote-deletion")


def test_only_related_candidates_have_link_commands(workspace, capsys):
    store, server, args = workspace
    store.write("note.txt", "Original\nbase")
    assert main([*args, "sync"]) == 0
    note = next(iter(store.load().notes.values()))
    del server.boxes["Notes"][note.uid]
    related = [
        server.add(encode_note(text, apple_uuid=note.apple_uuid))
        for text in ["Original\nfirst version", "Original\nsecond version"]
    ]
    server.add(encode_note("Unrelated\nItem24"))
    capsys.readouterr()
    assert main([*args, "sync"]) == 3
    output = capsys.readouterr()
    links = [cmd for cmd in printed_commands(output.err) if "link" in cmd]
    assert links == [
        ["appletextnotes", *args, "link", "--remote-uid", str(uid), "--", note.path]
        for uid in related
    ]
    assert "Item24" not in output.err
    assert main(links[0][1:]) == 0


def test_dry_run_does_not_offer_to_resolve_unrecorded_conflicts(workspace, capsys):
    store, server, args = workspace
    store.write("note.txt", "Title\nbase\n")
    assert main([*args, "sync"]) == 0
    note = next(iter(store.load().notes.values()))
    server.boxes["Notes"][note.uid][0] = encode_note("Title\nremote\n")
    store.remove(note.path)
    before = store.state_path.read_bytes()
    capsys.readouterr()
    assert main([*args, "sync", "--dry-run"]) == 3
    output = capsys.readouterr()
    assert json.loads(output.out)["conflicts"] == 1
    assert "resolve" not in output.err
    assert store.state_path.read_bytes() == before


def test_resolve_choices_are_mutually_exclusive(capsys):
    with pytest.raises(SystemExit) as error:
        main(["resolve", "--keep-local", "--accept-remote-deletion", "note.txt"])
    assert error.value.code == 2
    assert "not allowed" in capsys.readouterr().err
