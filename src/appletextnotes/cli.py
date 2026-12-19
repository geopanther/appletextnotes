"""Command-line interface. Offline diagnostics never require credentials."""

import argparse
import getpass
import shlex
import sys
import warnings
from pathlib import Path

from pydantic import SecretStr, ValidationError
from pydantic_settings import SettingsError

from appletextnotes import __version__
from appletextnotes.automation import run_once
from appletextnotes.engine import SyncEngine, SyncError
from appletextnotes.launchagent import LaunchAgentError, install_launch_agent
from appletextnotes.settings import Settings
from appletextnotes.storage import Storage, StorageError
from appletextnotes.transport import IMAPTransport, TransportError


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="appletextnotes", description="Synchronize IMAP notes as plain text."
    )
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--workspace", type=Path, default=Path.cwd())
    root.add_argument("--non-interactive", action="store_true", help="Never prompt for a password.")
    root.add_argument(
        "--env-file",
        type=Path,
        help="Dotenv override (default: workspace and current-directory .env).",
    )
    root.add_argument("--imap-server")
    root.add_argument("--imap-username")
    root.add_argument("--imap-folder")
    root.add_argument("--imap-port", type=int)
    root.add_argument("--imap-security", choices=["tls", "starttls"])
    root.add_argument("--indent-spaces", type=int)
    root.add_argument("--merge-command", help="JSON argv array with {local}, {base}, {remote}.")
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Initialize a workspace for the configured mailbox.")
    init.add_argument("--create-folder", action="store_true")
    init.add_argument(
        "--no-launch-agent", action="store_true", help="Skip macOS background sync installation."
    )
    commands.add_parser(
        "auto-sync", aliases=["watch"], help="Run one unattended sync for a launchd trigger."
    )
    status = commands.add_parser(
        "status", help="Read local synchronization state without connecting."
    )
    status.add_argument("--json", action="store_true")
    for name in ["pull", "push", "sync"]:
        command = commands.add_parser(name)
        command.add_argument("--dry-run", action="store_true")
    resolve = commands.add_parser("resolve")
    resolve.add_argument("file")
    resolution = resolve.add_mutually_exclusive_group()
    resolution.add_argument(
        "--keep-local",
        action="store_true",
        help="Resolve uncertain identity by uploading the local file as a separate new note.",
    )
    resolution.add_argument(
        "--accept-remote-deletion",
        action="store_true",
        help="Confirm no remote note belongs to this file and delete the local file.",
    )
    link = commands.add_parser("link")
    link.add_argument("file")
    link.add_argument("--remote-uid", type=int, required=True)
    return root


def discover(root: Path) -> Path:
    for path in [root, *root.parents]:
        if (path / ".appletextnotes" / "state.json").exists():
            return path
    return root


def prompt_password() -> SecretStr:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return SecretStr(getpass.getpass("IMAP password: "))
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning) as error:
        raise ValueError(
            "Unable to read IMAP password interactively; set APPLETEXTNOTES_IMAP_PASSWORD."
        ) from error


def print_conflict_commands(store: Storage, env_file: Path | None) -> None:
    executable = Path(sys.argv[0])
    command = (
        str(executable.absolute())
        if executable.name == "appletextnotes" and executable.is_file()
        else "appletextnotes"
    )
    argv = [command, "--workspace", str(store.root)]
    if env_file is not None:
        argv.extend(["--env-file", str(env_file.resolve())])
    for note in sorted(store.load().notes.values(), key=lambda note: note.path):
        if note.deleted or note.conflict is None:
            continue
        if note.conflict.kind == "identity":
            print(
                f"{note.path!r}: No remote counterpart could be identified reliably.",
                file=sys.stderr,
            )
            for remote in note.conflict.candidates:
                title = remote.text.split("\n", 1)[0]
                print(
                    f"Possible match with shared identifiers or saved content: "
                    f"UID {remote.uid}, title {title!r}. Link only if it is the same note:",
                    file=sys.stderr,
                )
                print(
                    shlex.join([*argv, "link", "--remote-uid", str(remote.uid), "--", note.path]),
                    file=sys.stderr,
                )
            if not note.conflict.candidates:
                print(
                    "No remote candidates share the saved identifiers or content.", file=sys.stderr
                )
            if store.read(note.path) is not None:
                print("To keep this file and upload it as a separate new note:", file=sys.stderr)
                print(
                    shlex.join([*argv, "resolve", "--keep-local", "--", note.path]),
                    file=sys.stderr,
                )
            print(
                "Or, to confirm its remote counterpart is gone and delete the local file:",
                file=sys.stderr,
            )
            print(
                shlex.join([*argv, "resolve", "--accept-remote-deletion", "--", note.path]),
                file=sys.stderr,
            )
        else:
            print(
                f"After editing {note.path!r} and removing all conflict markers, run:",
                file=sys.stderr,
            )
            print(shlex.join([*argv, "resolve", "--", note.path]), file=sys.stderr)


def main(argv: list[str] | None = None, *, interactive: bool = True) -> int:
    args = parser().parse_args(argv)
    transport = None
    try:
        root = args.workspace if args.command == "init" else discover(args.workspace)
        store = Storage(root)
        if args.command in {"auto-sync", "watch"}:
            store.load()
            original_argv = sys.argv[1:] if argv is None else argv
            command_index = max(
                index for index, argument in enumerate(original_argv) if argument == args.command
            )
            sync_argv = [*original_argv[:command_index], "sync"]
            return run_once(store, lambda: main(sync_argv, interactive=False))
        if args.command == "status":
            state = store.load()
            if args.json:
                print(state.model_dump_json(indent=2))
            else:
                print(
                    f"{len(state.notes)} notes, "
                    f"{sum(n.conflict is not None for n in state.notes.values())} conflicts, "
                    f"{len(state.pending)} pending operations"
                )
                for note in state.notes.values():
                    local = store.read(note.path)
                    label = (
                        "conflict"
                        if note.conflict
                        else "deleted"
                        if note.deleted
                        else "missing"
                        if local is None
                        else "modified"
                        if local != note.base_text
                        else "unchanged"
                    )
                    print(f"{note.path}: {label}")
            return 3 if any(n.conflict for n in state.notes.values()) else 0
        values = {
            key: value
            for key, value in vars(args).items()
            if key in Settings.model_fields and value is not None
        }
        values["_env_file"] = (
            args.env_file
            if args.env_file is not None
            else (store.root / ".env", Path.cwd() / ".env")
        )
        try:
            settings = Settings(**values)
            if (
                interactive
                and not args.non_interactive
                and settings.imap_server
                and settings.imap_username
                and settings.imap_password is None
            ):
                settings.imap_password = prompt_password()
            settings.require_network()
        except ValidationError as error:
            print("Invalid configuration:", file=sys.stderr)
            for detail in error.errors(
                include_input=False, include_context=False, include_url=False
            ):
                field, *path = detail["loc"]
                setting = f"APPLETEXTNOTES_{str(field).upper()}"
                setting += "".join(f"[{part}]" for part in path)
                print(f"  {setting}: {detail['msg']}", file=sys.stderr)
            return 2
        except (ValueError, SettingsError) as error:
            print(f"Invalid configuration: {error}", file=sys.stderr)
            return 2
        transport = IMAPTransport.connect(settings)
        engine = SyncEngine(store, transport, settings)
        if args.command == "init":
            if store.state_path.exists():
                if store.load().identity != settings.identity():
                    raise SyncError("workspace belongs to a different account or mailbox")
            else:
                engine.initialize(create_folder=args.create_folder)
            print(f"Initialized {root}")
            if not args.no_launch_agent:
                installed = install_launch_agent(store, settings, args.env_file)
                if installed is not None:
                    for path in installed:
                        print(f"Installed launch agent: {path}")
                    print(
                        "Background sync needs APPLETEXTNOTES_IMAP_PASSWORD in a dotenv file "
                        "or the user launchd environment; prompted passwords are not saved."
                    )
        elif args.command in {"sync", "pull", "push"}:
            result = engine.sync(mode=args.command, dry_run=args.dry_run)
            print(result.model_dump_json(indent=2))
            if result.conflicts and not args.dry_run:
                print_conflict_commands(store, args.env_file)
            return 3 if result.conflicts else 0
        elif args.command == "link":
            engine.link(args.file, args.remote_uid)
        else:
            engine.resolve(
                args.file,
                keep_local=args.keep_local,
                accept_remote_deletion=args.accept_remote_deletion,
            )
            if any(n.conflict for n in store.load().notes.values()):
                return 3
        return 0
    except LaunchAgentError as error:
        print(str(error), file=sys.stderr)
        return 1
    except SyncError as error:
        print(str(error), file=sys.stderr)
        return 2 if error.invalid else 1
    except StorageError, TransportError, OSError, UnicodeError:
        print("Operation failed; check workspace state and connection settings.", file=sys.stderr)
        return 1
    finally:
        if transport is not None:
            transport.close()
