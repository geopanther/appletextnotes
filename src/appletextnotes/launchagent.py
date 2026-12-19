"""Install per-workspace macOS user launch agents from packaged templates."""

import hashlib
import json
import os
import plistlib
import subprocess  # nosec B404 - fixed launchctl executable, no shell
import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from appletextnotes.settings import Settings
from appletextnotes.storage import Storage


class LaunchAgentError(Exception):
    pass


def install_launch_agent(
    store: Storage, settings: Settings, env_file: Path | None
) -> list[Path] | None:
    if sys.platform != "darwin":
        return None
    suffix = hashlib.sha256(os.fsencode(store.root)).hexdigest()[:16]
    arguments = [
        str(Path(sys.executable).absolute()),
        "-m",
        "appletextnotes",
        "--workspace",
        str(store.root),
        "--non-interactive",
    ]
    if env_file is not None:
        arguments.extend(["--env-file", str(env_file.resolve())])
    # Preserve effective non-secret settings, including CLI overrides. Passwords are
    # loaded afresh from dotenv files or the user's launchd environment on each sync.
    environment = {
        f"APPLETEXTNOTES_{key.upper()}": json.dumps(value)
        if isinstance(value, list)
        else str(value)
        for key, value in settings.model_dump(mode="json").items()
        if value is not None
    }
    environment["PATH"] = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    environment["PYTHONUNBUFFERED"] = "1"
    directory = Path.home() / "Library" / "LaunchAgents"
    domain = f"gui/{os.getuid()}"
    installed = []
    try:
        directory.mkdir(parents=True, exist_ok=True)
        store.meta.mkdir(parents=True, exist_ok=True)
        for kind in ("sync", "watch"):
            label = f"com.appletextnotes.{kind}.{suffix}"
            config = plistlib.loads(
                files("appletextnotes")
                .joinpath(f"templates/com.appletextnotes.{kind}.plist")
                .read_bytes()
            )
            config.update(
                Label=label,
                ProgramArguments=[*arguments, "pull" if kind == "sync" else "auto-sync"],
                WorkingDirectory=str(Path.cwd()),
                EnvironmentVariables=environment,
                StandardOutPath=str(store.meta / f"agent.{kind}.stdout.log"),
                StandardErrorPath=str(store.meta / f"agent.{kind}.stderr.log"),
            )
            if kind == "watch":
                config["WatchPaths"] = [
                    str(store.root),
                    *(str(store.path(name)) for name in store.discover()),
                ]
            target = directory / f"{label}.plist"
            fd, temporary = tempfile.mkstemp(prefix=f".{label}.", dir=directory)
            try:
                with os.fdopen(fd, "wb") as stream:
                    plistlib.dump(config, stream)
                os.replace(temporary, target)
            finally:
                Path(temporary).unlink(missing_ok=True)
            subprocess.run(  # nosec B603 - fixed executable, argv only
                ["/bin/launchctl", "bootout", f"{domain}/{label}"],
                shell=False,
                check=False,
                capture_output=True,
                timeout=30,
            )
            subprocess.run(  # nosec B603 - fixed executable, argv only
                ["/bin/launchctl", "bootstrap", domain, str(target)],
                shell=False,
                check=True,
                capture_output=True,
                timeout=30,
            )
            installed.append(target)
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchAgentError(
            "Workspace initialized, but launch agent installation failed. "
            "Run init again from a logged-in macOS GUI session to retry."
        ) from error
    return installed
