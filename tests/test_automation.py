import os
import plistlib
import subprocess

import pytest

from appletextnotes.automation import snapshot, watch
from appletextnotes.launchagent import LaunchAgentError, install_launch_agent
from appletextnotes.settings import Settings
from appletextnotes.storage import Storage


def test_snapshot_tracks_only_note_content(tmp_path):
    store = Storage(tmp_path)
    note = tmp_path / "note.txt"
    note.write_text("first")
    original = snapshot(store)
    note.touch()
    (tmp_path / "ignored.md").write_text("ignored")
    (tmp_path / "note_remote-conflict.txt").write_text("conflict")
    (tmp_path / ".appletextnotes").mkdir()
    (store.meta / "state.json").write_text("metadata")
    assert snapshot(store) == original
    note.write_text("other")
    assert snapshot(store) != original
    note.unlink()
    assert snapshot(store) == {}


def test_watch_syncs_edits_and_remote_timer(tmp_path, monkeypatch):
    clock = [0.0]
    calls = []
    steps = iter([2, 4, 6, 8, 600])
    note = tmp_path / "note.txt"
    note.write_text("before")

    def sleep(seconds):
        assert seconds == 2
        try:
            clock[0] = next(steps)
        except StopIteration:
            raise KeyboardInterrupt from None
        if clock[0] == 2:
            (tmp_path / "ignored.md").write_text("ignored")
        if clock[0] == 4:
            note.write_text("edited")
        if clock[0] == 6:
            (tmp_path / "new.txt").write_text("new")
        if clock[0] == 8:
            note.unlink()

    monkeypatch.setattr("appletextnotes.automation.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("appletextnotes.automation.time.sleep", sleep)

    def sync():
        calls.append(clock[0])
        return 0

    assert watch(Storage(tmp_path), sync) == 0
    # Local edits do not postpone the remote check at ten minutes.
    assert calls == [0, 4, 6, 8, 600]


def test_watch_retries_failures_and_preserves_edits_during_sync(tmp_path, monkeypatch):
    clock = [0.0]
    calls = []
    steps = iter([2, 4, 32, 34])
    note = tmp_path / "note.txt"
    note.write_text("before")

    def sync():
        calls.append(clock[0])
        if len(calls) == 1:
            note.write_text("edited while syncing")
            return 0
        return 1

    def sleep(seconds):
        try:
            clock[0] = next(steps)
        except StopIteration:
            raise KeyboardInterrupt from None

    monkeypatch.setattr("appletextnotes.automation.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("appletextnotes.automation.time.sleep", sleep)
    assert watch(Storage(tmp_path), sync) == 0
    assert calls == [0, 2, 32]


def test_launch_agent_template_and_installation(tmp_path, monkeypatch):
    monkeypatch.setattr("appletextnotes.launchagent.sys.platform", "darwin")
    monkeypatch.setattr("appletextnotes.launchagent.Path.home", lambda: tmp_path / "home")
    commands = []

    def run(argv, **kwargs):
        commands.append(argv)
        assert kwargs["shell"] is False
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr("appletextnotes.launchagent.subprocess.run", run)
    workspace = tmp_path / "notes & spaces"
    workspace.mkdir()
    settings = Settings(imap_server="example.org", imap_username="user", imap_password="NEVER-SAVE")
    dotenv = tmp_path / "custom.env"
    installed = install_launch_agent(Storage(workspace), settings, dotenv)
    assert installed is not None
    assert installed.parent == tmp_path / "home/Library/LaunchAgents"
    assert installed.stat().st_mode & 0o777 == 0o600
    config = plistlib.loads(installed.read_bytes())
    assert config["KeepAlive"] is True
    assert config["RunAtLoad"] is True
    assert config["WorkingDirectory"] == str(tmp_path)
    assert config["ProgramArguments"][1:] == [
        "-m",
        "appletextnotes",
        "--workspace",
        str(workspace),
        "--env-file",
        str(dotenv),
        "watch",
    ]
    assert config["EnvironmentVariables"]["APPLETEXTNOTES_IMAP_SERVER"] == "example.org"
    assert "NEVER-SAVE" not in installed.read_text()
    assert "APPLETEXTNOTES_IMAP_PASSWORD" not in config["EnvironmentVariables"]
    assert commands[-1][-2:] == [f"gui/{os.getuid()}", str(installed)]
    # Reinstallation replaces one job; different workspaces get independent jobs.
    assert install_launch_agent(Storage(workspace), settings, None) == installed
    other = tmp_path / "other"
    other.mkdir()
    assert install_launch_agent(Storage(other), settings, None) != installed


def test_launch_agent_skips_other_platforms(tmp_path, monkeypatch):
    monkeypatch.setattr("appletextnotes.launchagent.sys.platform", "linux")
    assert install_launch_agent(Storage(tmp_path), Settings(), None) is None


@pytest.mark.parametrize(
    "failure", [OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError]
)
def test_launch_agent_reports_activation_failure(tmp_path, monkeypatch, failure):
    monkeypatch.setattr("appletextnotes.launchagent.sys.platform", "darwin")
    monkeypatch.setattr("appletextnotes.launchagent.Path.home", lambda: tmp_path / "home")

    def run(argv, **kwargs):
        if argv[1] == "bootout":
            return subprocess.CompletedProcess(argv, 3)
        if failure is OSError:
            raise OSError("private details")
        if failure is subprocess.TimeoutExpired:
            raise failure(argv, 30)
        raise failure(1, argv)

    monkeypatch.setattr("appletextnotes.launchagent.subprocess.run", run)
    with pytest.raises(LaunchAgentError, match="launch agent"):
        install_launch_agent(Storage(tmp_path), Settings(), None)


def test_snapshot_handles_editor_removal(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    monkeypatch.setattr(store, "discover", lambda: ["already-removed.txt"])
    assert snapshot(store) == {}


def test_watch_retries_unreadable_files(tmp_path, monkeypatch, capsys):
    from appletextnotes.storage import StorageError

    reads = [StorageError("private path"), {}, {}]
    calls = []

    def read(store):
        value = reads.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def sleep(seconds):
        if not reads:
            raise KeyboardInterrupt

    monkeypatch.setattr("appletextnotes.automation.snapshot", read)
    monkeypatch.setattr("appletextnotes.automation.time.monotonic", lambda: 0)
    monkeypatch.setattr("appletextnotes.automation.time.sleep", sleep)
    assert watch(Storage(tmp_path), lambda: calls.append("sync") or 3) == 0
    assert calls == ["sync"]
    assert "retrying" in capsys.readouterr().err
