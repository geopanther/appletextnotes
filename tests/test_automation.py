import os
import plistlib
import subprocess

import pytest

from appletextnotes.automation import Checkpoint, run_once, snapshot
from appletextnotes.launchagent import LaunchAgentError, install_launch_agent
from appletextnotes.settings import Settings
from appletextnotes.storage import Storage, StorageError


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


def test_one_shot_sync_filters_unrelated_events_and_detects_note_changes(tmp_path):
    store = Storage(tmp_path)
    calls = []
    note = tmp_path / "note.txt"
    note.write_text("before")

    def sync():
        calls.append("sync")
        return 0

    assert run_once(store, sync) == 0
    checkpoint = store.meta / "agent-checkpoint.json"
    before = checkpoint.stat().st_mtime_ns
    (tmp_path / "ignored.md").write_text("ignored")
    (store.meta / "agent.stdout.log").write_text("unrelated output")
    assert run_once(store, sync) == 0
    assert checkpoint.stat().st_mtime_ns == before
    note.write_text("edited")
    assert run_once(store, sync) == 0
    (tmp_path / "new.txt").write_text("new")
    assert run_once(store, sync) == 0
    (tmp_path / "new.txt").rename(tmp_path / "renamed.txt")
    assert run_once(store, sync) == 0
    note.unlink()
    assert run_once(store, sync) == 0
    assert run_once(store, sync) == 0
    assert calls == ["sync"] * 5


def test_one_shot_preserves_edits_during_sync_and_retries_failed_launches(tmp_path):
    store = Storage(tmp_path)
    note = tmp_path / "note.txt"
    note.write_text("before")
    calls = []

    def sync():
        calls.append("sync")
        if len(calls) == 1:
            note.write_text("edited while syncing")
            return 0
        return 1

    assert run_once(store, sync) == 0
    checkpoint = (store.meta / "agent-checkpoint.json").read_bytes()
    assert run_once(store, sync) == 1
    assert run_once(store, sync) == 1
    assert (store.meta / "agent-checkpoint.json").read_bytes() == checkpoint
    assert len(calls) == 3


def test_conflicts_do_not_cause_a_relaunch_loop(tmp_path):
    calls = []

    def sync():
        calls.append("sync")
        return 3

    assert run_once(Storage(tmp_path), sync) == 3
    assert run_once(Storage(tmp_path), sync) == 0
    assert calls == ["sync"]


@pytest.mark.parametrize("contents", ["invalid", '{"remote_checked_at": -1}', '{"notes": []}'])
def test_invalid_optimization_cache_is_rebuilt(tmp_path, contents):
    store = Storage(tmp_path)
    store.meta.mkdir()
    checkpoint = store.meta / "agent-checkpoint.json"
    checkpoint.write_text(contents)
    calls = []
    assert run_once(store, lambda: calls.append("sync") or 0) == 0
    assert calls == ["sync"]
    assert Checkpoint.model_validate_json(checkpoint.read_bytes()).notes == {}


def test_repeated_triggers_with_unchanged_files_do_not_sync(tmp_path):
    calls = []
    store = Storage(tmp_path)
    assert run_once(store, lambda: calls.append("sync") or 0) == 0
    assert run_once(store, lambda: calls.append("sync") or 0) == 0
    assert calls == ["sync"]


def test_checkpoint_symlinks_are_rejected(tmp_path):
    store = Storage(tmp_path)
    store.meta.mkdir()
    target = tmp_path / "private.json"
    target.write_text("private")
    (store.meta / "agent-checkpoint.json").symlink_to(target)
    with pytest.raises(StorageError, match="symlinks"):
        run_once(store, lambda: pytest.fail("must not sync"))
    assert target.read_text() == "private"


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
    (workspace / "note.txt").write_text("note")
    (workspace / "note_remote-conflict.txt").write_text("companion")
    (workspace / "ignored.md").write_text("other")
    settings = Settings(imap_server="example.org", imap_username="user", imap_password="NEVER-SAVE")
    dotenv = tmp_path / "custom.env"
    installed = install_launch_agent(Storage(workspace), settings, dotenv)
    assert installed is not None
    assert len(installed) == 2
    remote, local = [plistlib.loads(path.read_bytes()) for path in installed]
    assert remote["StartInterval"] == 600
    assert remote["RunAtLoad"] is True
    assert "WatchPaths" not in remote
    assert "StartInterval" not in local
    assert "RunAtLoad" not in local
    assert local["WatchPaths"] == [str(workspace), str(workspace / "note.txt")]
    for path, config, command in zip(
        installed, (remote, local), ("pull", "auto-sync"), strict=True
    ):
        assert path.parent == tmp_path / "home/Library/LaunchAgents"
        assert path.stat().st_mode & 0o777 == 0o600
        assert "KeepAlive" not in config
        assert config["LimitLoadToSessionType"] == "Aqua"
        assert config["WorkingDirectory"] == str(tmp_path)
        assert config["ProgramArguments"][1:] == [
            "-m",
            "appletextnotes",
            "--workspace",
            str(workspace),
            "--non-interactive",
            "--env-file",
            str(dotenv),
            command,
        ]
        assert config["EnvironmentVariables"]["APPLETEXTNOTES_IMAP_SERVER"] == "example.org"
        assert "NEVER-SAVE" not in path.read_text()
        assert "APPLETEXTNOTES_IMAP_PASSWORD" not in config["EnvironmentVariables"]
    assert commands[-1][-2:] == [f"gui/{os.getuid()}", str(installed[-1])]
    assert commands[0] == ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{remote['Label']}"]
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
