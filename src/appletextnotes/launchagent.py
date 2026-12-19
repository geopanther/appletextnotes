"""Install a per-workspace macOS user launch agent from the packaged template."""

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


def install_launch_agent(store: Storage, settings: Settings, env_file: Path | None) -> Path | None:
    if sys.platform != "darwin":
        return None
    suffix = hashlib.sha256(os.fsencode(store.root)).hexdigest()[:16]
    label = f"com.appletextnotes.sync.{suffix}"
    config = plistlib.loads(
        files("appletextnotes").joinpath("templates/com.appletextnotes.sync.plist").read_bytes()
    )
    arguments = [
        str(Path(sys.executable).absolute()),
        "-m",
        "appletextnotes",
        "--workspace",
        str(store.root),
    ]
    if env_file is not None:
        arguments.extend(["--env-file", str(env_file.resolve())])
    arguments.append("watch")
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
    config.update(
        Label=label,
        ProgramArguments=arguments,
        WorkingDirectory=str(Path.cwd()),
        EnvironmentVariables=environment,
        StandardOutPath=str(store.meta / "agent.stdout.log"),
        StandardErrorPath=str(store.meta / "agent.stderr.log"),
    )
    target = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        store.meta.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{label}.", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                plistlib.dump(config, stream)
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)
        domain = f"gui/{os.getuid()}"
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
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchAgentError(
            "Workspace initialized, but launch agent installation failed. "
            "Run init again from a logged-in macOS user session to retry."
        ) from error
    return target
