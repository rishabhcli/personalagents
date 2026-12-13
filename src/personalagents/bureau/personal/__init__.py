"""Private, operator-invoked tasks. Never imported by the gateway or VM agent."""

import json
import os
import re
import secrets
import stat
import subprocess
from datetime import datetime
from pathlib import Path


class PersonalError(Exception):
    """Safe text for the operator. Never include command output or private values."""


def directory() -> Path:
    path = Path.home() / "Library" / "Application Support" / "Bureau Personal"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PersonalError("Bureau Personal must be a private directory owned by you (mode 700).")
    return path


def run_local(command: list[str], *, data: str = "", timeout: int = 30) -> str:
    """Keep repo secrets, alternate hosts, debug flags and token overrides out of child processes."""
    try:
        result = subprocess.run(
            command,
            cwd=Path.home(),
            env={"HOME": str(Path.home()), "PATH": os.environ["PATH"], "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"},
            input=data,
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise PersonalError(
            f"{Path(command[0]).name} failed or timed out. Check the local installation and sign-in."
        ) from None
    return result.stdout


def create_private(path: Path, content: str) -> None:
    # O_EXCL also refuses dangling symlinks. Never overwrite an existing grant or report.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        if path.read_text(encoding="utf-8") != content:
            raise PersonalError("The saved file could not be verified.")
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def result_path(run_id: str) -> Path:
    if not re.fullmatch(r"personal-[0-9a-f]{24}", run_id):
        raise PersonalError("Invalid personal task.")
    return directory() / f"{run_id}.md"


def save_report(prefix: str, content: str, *, run_id: str | None = None) -> Path:
    path = (
        result_path(run_id)
        if run_id
        else directory() / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.md"
    )
    create_private(path, content)
    return path


def grant_path(alias: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", alias):
        raise PersonalError("Use a short lower-case account alias with letters, numbers and hyphens.")
    return directory() / f"{alias}.json"


def read_grant(alias: str) -> dict:
    path = grant_path(alias)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise PersonalError("No readable grant for this account. Use personal connect first.") from None
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 2048:
            raise PersonalError("Account grants must be private regular files owned by you (mode 600).")
        grant = json.load(f)
    if not isinstance(grant, dict):
        raise PersonalError("Invalid account grant.")
    return grant


def grant_access(alias: str, grant: dict) -> None:
    try:
        create_private(grant_path(alias), json.dumps(grant))
    except FileExistsError:
        raise PersonalError("Alias already enrolled. Disconnect it first to change permissions.") from None


def read_report_text(run_id: str) -> str:
    """Serve only an owned, private report to the local, same-origin reader."""
    fd = os.open(result_path(run_id), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ValueError("Invalid report")
        return f.read()
