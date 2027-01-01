#!/usr/bin/env python3
"""The host's upgrade program (internal #749, the internal design notes).

Runs as root from optigate-upgrade.service, which systemd starts when the
dashboard drops a request file, and at boot, to finish an upgrade the box was
turned off in the middle of (internal #823). The dashboard can only ask: this program
reads nothing from the request but an action and a version number, and
upgrades only to a release tag signed by a key the installed version
already trusts.

    optigate_upgrade.py run --checkout DIR
    optigate_upgrade.py record-installed --checkout DIR
    optigate_upgrade.py restore-database --checkout DIR

setup.sh runs record-installed at the end of every run, and
restore-database (through OG_SETUP_BEFORE_UP) when going back.

Stdlib only; installed with common/release_version.py beside it."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from release_version import Version

STATE_DIR = Path(os.environ.get("OG_UPGRADE_STATE_DIR", "/var/lib/optigate/upgrade"))
REQUEST_DIR = Path(os.environ.get("OG_UPGRADE_REQUEST_DIR", "/var/lib/optigate/upgrade-request"))
# Its own folder, root's alone: /var/log/optigate belongs to the diagnostics account.
LOG_PATH = Path(os.environ.get("OG_UPGRADE_LOG", "/var/log/optigate-upgrade/upgrade.log"))
LOG_DIR_MODE = 0o750
LOG_MODE = 0o640
# .env and the database copy: root's alone.
SECRET_MODE = 0o600
PROGRAM = Path(__file__).resolve()

REQUEST_FILE = "request.json"
INSTALLED_FILE = "installed.json"
STATUS_FILE = "status.json"
SIGNERS_FILE = "allowed_signers"
BACKUP_DIR = "backup"
BACKUP_META = "meta.json"
BACKUP_DATABASE = "optigate.db"
BACKUP_ENV = "env"
# What going back would reach, for the dashboard: the backup folder itself is root's alone.
GO_BACK_FILE = "go_back.json"
LOCK_FILE = "lock"
CHECKOUT_SIGNERS = Path("upgrade") / SIGNERS_FILE

UPGRADE = "upgrade"
GO_BACK = "go_back"
ACTIONS = (UPGRADE, GO_BACK)

PHASES = ("checking", "fetching", "verifying", "backing_up", "restoring", "installing", "done", "failed", "refused")
FINAL_PHASES = ("done", "failed", "refused")

DASHBOARD_CONTAINER = "optigate-dashboard"
UPGRADE_REF_PREFIX = "refs/optigate-upgrade/"

GIGABYTE = 1024 ** 3
MIN_FREE_BYTES = 5 * GIGABYTE
MAX_REQUEST_BYTES = 4096
LOG_TAIL_LINES = 40
STATUS_EVERY_SECONDS = 3.0
FETCH_TIMEOUT_SECONDS = 300
COMMAND_TIMEOUT_SECONDS = 120
COPY_TIMEOUT_SECONDS = 30 * 60
SETUP_TIMEOUT_SECONDS = 2 * 60 * 60
# Going back restores a copy this old at most: past it, too much has changed since.
GO_BACK_DAYS = 7
SECONDS_PER_DAY = 24 * 60 * 60
# git checks SSH signatures from 2.34 on.
MIN_GIT = (2, 34)

# Not on Windows, where only the tests run.
_NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NO_BLOCK = getattr(os, "O_NONBLOCK", 0)

# Belt and braces: the checkout is root's own (CheckoutOwner), and still
# nothing in its .git may run code (hooks, fsmonitor, an ssh helper).
_NO_REPO_CODE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                 "-c", "core.sshCommand=ssh", "-c", "protocol.ext.allow=never")

# git picks the program by the signature's own kind, so a PGP or X.509 one would be checked against root's
# keyring instead of the release key (internal #823).
_ONLY_SSH_SIGNATURES = ("-c", "gpg.format=ssh", "-c", "gpg.openpgp.program=/bin/false",
                        "-c", "gpg.x509.program=/bin/false")

_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_GIT_VERSION = re.compile(r"git version (\d+)\.(\d+)")
_URL_USER = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*://)[^/@]*@")

_BACKUP_SCRIPT = """
import sqlite3, sys
source = sqlite3.connect(sys.argv[1])
target = sqlite3.connect(sys.argv[2])
source.backup(target)
target.close()
source.close()
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def flush_to_disk() -> None:
    """A power cut right after this keeps every file written before it."""
    getattr(os, "sync", lambda: None)()  # Not on Windows, where only the tests run.


def _age_days(stamp: object) -> float:
    """Days since an ISO time from now_iso(); unreadable counts as too old."""
    try:
        then = datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return float("inf")
    return (datetime.now(timezone.utc) - then).total_seconds() / SECONDS_PER_DAY


class UpgradeError(RuntimeError):
    """A step failed; the message is shown to the admin."""


class Refused(UpgradeError):
    """The request was not acted on; nothing on the box changed."""


class CommandRunner:
    """Runs one program, raising UpgradeError with the end of its output when it fails."""

    def run(self, args: list[str], *, cwd: Path | None = None, timeout: float = COMMAND_TIMEOUT_SECONDS,
            env: dict[str, str] | None = None) -> str:
        try:
            done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                                  env=env, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise UpgradeError(f"{args[0]} {args[1] if len(args) > 1 else ''} took too long") from None
        except OSError as exc:
            raise UpgradeError(f"couldn't run {args[0]}: {exc}") from None

        if done.returncode != 0:
            output = (done.stderr or done.stdout).strip().splitlines()[-3:]
            raise UpgradeError(f"{args[0]} {args[1] if len(args) > 1 else ''} failed: {' '.join(output)}")

        return done.stdout


class JsonFile:
    """A small JSON object on disk, replaced whole."""

    def __init__(self, path: Path, mode: int = 0o644) -> None:
        self._path = path
        self._mode = mode

    def load(self) -> dict | None:
        try:
            value = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def save(self, value: dict) -> None:
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.unlink(missing_ok=True)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW, self._mode)

        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, sort_keys=True, indent=1)

        os.chmod(temporary, self._mode)
        os.replace(temporary, self._path)


class PlainFileCopy:
    """Copies one regular file and never follows a link at either end: root
    copies files out of a checkout another account may own."""

    def __init__(self, mode: int) -> None:
        self._mode = mode

    def copy(self, source: Path, target: Path) -> None:
        descriptor = os.open(source, os.O_RDONLY | _NO_FOLLOW | _NO_BLOCK | getattr(os, "O_BINARY", 0))

        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise UpgradeError(f"{source} isn't a plain file")
            content = handle.read()

        temporary = target.with_name(target.name + ".tmp")
        temporary.unlink(missing_ok=True)
        written = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW | getattr(os, "O_BINARY", 0),
                          self._mode)

        with os.fdopen(written, "wb") as handle:
            handle.write(content)

        os.chmod(temporary, self._mode)
        os.replace(temporary, target)


class UpgradeRequest:
    """What the dashboard asked for. Only these fields are read from the file."""

    def __init__(self, request_id: str, action: str, version: Version | None) -> None:
        if not _REQUEST_ID.fullmatch(request_id):
            raise Refused("the request has no valid id")
        if action not in ACTIONS:
            raise Refused(f"unknown action {action!r}")
        if action == UPGRADE and version is None:
            raise Refused("the request names no release version")

        self.id = request_id
        self.action = action
        self.version = version

    @classmethod
    def take(cls, directory: Path) -> UpgradeRequest | None:
        """Reads and removes the request file. None when there is none."""
        path = directory / REQUEST_FILE

        try:
            descriptor = os.open(path, os.O_RDONLY | _NO_FOLLOW | _NO_BLOCK | getattr(os, "O_BINARY", 0))
        except FileNotFoundError:
            return None
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise Refused(f"the request file can't be read: {exc}") from None

        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise Refused("the request isn't a plain file")
            raw = os.read(descriptor, MAX_REQUEST_BYTES + 1)
        finally:
            os.close(descriptor)
            # A folder can't be unlinked; it is refused above all the same.
            if not path.is_dir():
                path.unlink(missing_ok=True)

        if len(raw) > MAX_REQUEST_BYTES:
            raise Refused("the request file is too large")

        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise Refused("the request file isn't JSON") from None

        if not isinstance(body, dict):
            raise Refused("the request file isn't a JSON object")

        return cls(str(body.get("id", "")), str(body.get("action", "")), Version.parse(body.get("version")))


class Status:
    """status.json: the step the upgrade is on, for the dashboard."""

    def __init__(self, state_dir: Path, request: UpgradeRequest | None, from_version: str | None) -> None:
        self._file = JsonFile(state_dir / STATUS_FILE)
        self._value = {
            "request_id": request.id if request else None,
            "action": request.action if request else None,
            "from_version": from_version,
            "to_version": str(request.version) if request and request.version else None,
            "phase": "checking",
            "detail": "",
            "log_tail": [],
            "started_at": now_iso(),
            "updated_at": now_iso(),
        }

    def to_version(self, version: str | None) -> None:
        self._value["to_version"] = version

    def step(self, phase: str, detail: str = "", log_tail: list[str] | None = None) -> None:
        if phase not in PHASES:
            raise ValueError(f"unknown phase {phase!r}")

        self._value["phase"] = phase
        self._value["detail"] = detail
        if log_tail is not None:
            self._value["log_tail"] = log_tail[-LOG_TAIL_LINES:]
        self._value["updated_at"] = now_iso()
        self._file.save(self._value)


class InterruptedUpgrade:
    """An upgrade, or going back, that never reached its end: the box was turned off, or the program was stopped."""

    def __init__(self, request: UpgradeRequest, from_version: str | None) -> None:
        self.request = request
        self.from_version = from_version

    @classmethod
    def find(cls, state_dir: Path) -> InterruptedUpgrade | None:
        value = JsonFile(state_dir / STATUS_FILE).load()
        if value is None or value.get("phase") in FINAL_PHASES:
            return None

        try:
            request = UpgradeRequest(str(value.get("request_id")), str(value.get("action")),
                                     Version.parse(value.get("to_version")))
        except Refused:
            return None
        return cls(request, value.get("from_version"))


class CheckoutOwner:
    """Refuses a checkout another account could change: whoever can edit
    setup.sh or .git/config while root runs them has root. The default
    install (/opt/optigate, install.sh) is root's own."""

    # What root runs or reads from the checkout.
    WATCHED = (".", ".git", ".git/config", "setup.sh", "upgrade", "upgrade/allowed_signers")
    OTHERS_WRITE = stat.S_IWGRP | stat.S_IWOTH

    def __init__(self, path: Path, top: Path = Path("/")) -> None:
        self._path = path
        self._top = top

    def check(self) -> None:
        if not hasattr(os, "getuid"):
            return

        # The folders above it too, up to top: whoever can write one can swap the checkout.
        above = [folder for folder in self._path.parents if folder == self._top or self._top in folder.parents]
        places = [self._path / name for name in self.WATCHED] + above

        for place in places:
            try:
                info = os.lstat(place)
            except FileNotFoundError:
                continue

            if info.st_uid != os.getuid() or info.st_mode & self.OTHERS_WRITE or stat.S_ISLNK(info.st_mode):
                raise Refused(
                    f"{place} can be changed by another account, and the upgrade runs as root; "
                    f"upgrade by hand, or make the checkout root's alone: sudo chown -R root:root {self._path} "
                    f"&& sudo chmod -R go-w {self._path}"
                )


class Checkout:
    """The git checkout the box runs from. git runs with safe.directory set,
    since record-installed also runs on checkouts other accounts own."""

    def __init__(self, path: Path, runner: CommandRunner) -> None:
        if not (path / ".git").exists():
            raise UpgradeError(f"{path} isn't a git checkout")

        self.path = path
        self._runner = runner

    def git(self, *args: str, timeout: float = COMMAND_TIMEOUT_SECONDS, env: dict[str, str] | None = None) -> str:
        command = ["git", "-c", f"safe.directory={self.path}", *_NO_REPO_CODE, "-C", str(self.path), *args]
        return self._runner.run(command, timeout=timeout, env=env).strip()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def release_at_head(self) -> Version | None:
        """The highest release tag on the checked-out commit, if any."""
        versions = [Version.from_tag(tag) for tag in self.git("tag", "--points-at", "HEAD").splitlines()]
        versions = [version for version in versions if version is not None]
        return max(versions) if versions else None

    def origin(self) -> str:
        try:
            return self.git("remote", "get-url", "origin")
        except UpgradeError:
            return ""

    def is_clean(self) -> bool:
        return self.git("status", "--porcelain", "--untracked-files=no") == ""

    def fetch_tag(self, tag: str) -> str:
        """Fetches the tag into a ref of its own, so a local tag of the same
        name is never trusted. Returns the tag object's id."""
        ref = f"{UPGRADE_REF_PREFIX}{tag}"
        self.git("fetch", "--no-tags", "--quiet", "origin", f"+refs/tags/{tag}:{ref}", timeout=FETCH_TIMEOUT_SECONDS)
        return self.git("rev-parse", ref)

    def tag_names(self, tag_object: str) -> str:
        """The name the signed tag object itself carries."""
        if self.git("cat-file", "-t", tag_object) != "tag":
            raise UpgradeError("the release tag isn't a signed tag")

        for line in self.git("cat-file", "tag", tag_object).splitlines():
            if line.startswith("tag "):
                return line[len("tag "):]

        raise UpgradeError("the release tag has no name")

    def verify(self, tag_object: str, signers: Path) -> None:
        if not signers.is_file() or not self._has_keys(signers):
            raise UpgradeError("this box has no release signing key to check against")
        self._check_git_version()

        try:
            self.git(*_ONLY_SSH_SIGNATURES, "-c", f"gpg.ssh.allowedSignersFile={signers}", "verify-tag", tag_object)
        except UpgradeError:
            raise UpgradeError("the release isn't signed by OptiGate's release key") from None

    def commit_of(self, tag_object: str) -> str:
        return self.git("rev-parse", f"{tag_object}^{{commit}}")

    def set_tag(self, tag: str, tag_object: str) -> None:
        self.git("update-ref", f"refs/tags/{tag}", tag_object)

    def switch_to(self, commit: str) -> None:
        self.git("-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", commit)

    def _check_git_version(self) -> None:
        """An older git fails every check as a bad signature: say why instead."""
        found = _GIT_VERSION.search(self._runner.run(["git", "--version"]))
        if found and (int(found.group(1)), int(found.group(2))) < MIN_GIT:
            need = ".".join(str(part) for part in MIN_GIT)
            raise UpgradeError(f"this box's git is too old to check a release's signature "
                               f"(it has {found.group(1)}.{found.group(2)}, OptiGate needs {need} or newer)")

    @staticmethod
    def _has_keys(signers: Path) -> bool:
        lines = signers.read_text(encoding="utf-8").splitlines()
        return any(line.strip() and not line.lstrip().startswith("#") for line in lines)


class Installed:
    """installed.json: the release the box runs, or none for a development checkout."""

    def __init__(self, state_dir: Path) -> None:
        self._state_dir = state_dir
        self._file = JsonFile(state_dir / INSTALLED_FILE)

    def record(self, checkout: Checkout) -> dict:
        """Also keeps the checkout's release key list: the one the next upgrade is checked against."""
        version = checkout.release_at_head()
        value = {
            "version": str(version) if version else None,
            "commit": checkout.head(),
            # A user name or token in the address stays out of a file the dashboard reads.
            "repository": _URL_USER.sub(r"\1", checkout.origin()),
            "recorded_at": now_iso(),
        }

        signers = checkout.path / CHECKOUT_SIGNERS
        if os.path.lexists(signers):
            PlainFileCopy(0o644).copy(signers, self._state_dir / SIGNERS_FILE)

        self._file.save(value)
        self._forget_go_back(value["commit"])
        return value

    def _forget_go_back(self, commit: str) -> None:
        """A box put on another version by hand no longer fits the copy: stop offering it."""
        meta_file = JsonFile(self._state_dir / BACKUP_DIR / BACKUP_META, SECRET_MODE)
        meta = meta_file.load()
        if meta is not None and commit != meta.get("to_commit"):
            (self._state_dir / GO_BACK_FILE).unlink(missing_ok=True)
            meta_file.save(dict(meta, replaced=True))

    def load(self) -> dict | None:
        return self._file.load()

    def signers(self) -> Path:
        return self._state_dir / SIGNERS_FILE


class Database:
    """The database and .env, copied aside before an upgrade and put back to go back.
    A one-off container of the dashboard's image does the copy, with SQLite's
    own backup, so it is consistent while the box runs."""

    def __init__(self, runner: CommandRunner, container: str = DASHBOARD_CONTAINER) -> None:
        self._runner = runner
        self._container = container

    def back_up(self, backup_dir: Path, checkout: Path) -> None:
        self._copy(backup_dir, "/config/optigate.db", f"/upgrade-backup/{BACKUP_DATABASE}")

        env = checkout / ".env"
        if os.path.lexists(env):
            PlainFileCopy(SECRET_MODE).copy(env, backup_dir / BACKUP_ENV)

    def restore(self, backup_dir: Path, checkout: Path) -> None:
        """Stops the box's containers first: nothing may write while the database goes back."""
        project = self._runner.run(
            ["docker", "inspect", "-f", '{{index .Config.Labels "com.docker.compose.project"}}', self._container]
        ).strip()
        running = self._runner.run(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}"])
        ids = running.split()
        if ids:
            self._runner.run(["docker", "stop", *ids], timeout=COPY_TIMEOUT_SECONDS)

        try:
            self._copy(backup_dir, f"/upgrade-backup/{BACKUP_DATABASE}", "/config/optigate.db")
        except UpgradeError:
            # Never leave the box down: the containers it stopped run again, on
            # the database as it was. setup.sh then stops at the hook.
            if ids:
                self._runner.run(["docker", "start", *ids], timeout=COPY_TIMEOUT_SECONDS)
            raise

        env = backup_dir / BACKUP_ENV
        if env.is_file():
            PlainFileCopy(SECRET_MODE).copy(env, checkout / ".env")

    def _copy(self, backup_dir: Path, source: str, target: str) -> None:
        image = self._runner.run(["docker", "inspect", "-f", "{{.Config.Image}}", self._container]).strip()
        self._runner.run([
            "docker", "run", "--rm", "--network", "none", "--user", "0:0",
            "--volumes-from", self._container, "-v", f"{backup_dir}:/upgrade-backup",
            "--entrypoint", "python3", image, "-c", _BACKUP_SCRIPT, source, target,
        ], timeout=COPY_TIMEOUT_SECONDS)


class Setup:
    """Runs setup.sh without a terminal, its output to the log and the end of it to the status."""

    def __init__(self, checkout: Path, log_path: Path, status: Status) -> None:
        self._checkout = checkout
        self._log_path = log_path
        self._status = status

    def run(self, phase: str, detail: str, extra_env: dict[str, str] | None = None) -> None:
        env = dict(os.environ, **(extra_env or {}))
        tail: deque[str] = deque(maxlen=LOG_TAIL_LINES)
        last_status = 0.0

        with self._open_log() as log:
            log.write(f"\n=== {now_iso()} {detail}\n")
            # Its own process group, so the timeout stops docker compose too, not only bash.
            process = subprocess.Popen(["bash", "./setup.sh"], cwd=self._checkout, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, errors="replace",
                                       start_new_session=True)
            assert process.stdout is not None
            watchdog = threading.Timer(SETUP_TIMEOUT_SECONDS, self._stop, [process])
            watchdog.daemon = True
            watchdog.start()

            try:
                for line in process.stdout:
                    log.write(line)
                    tail.append(line.rstrip("\n"))

                    if time.monotonic() - last_status >= STATUS_EVERY_SECONDS:
                        log.flush()
                        self._status.step(phase, detail, list(tail))
                        last_status = time.monotonic()

                code = process.wait()
            finally:
                watchdog.cancel()

        self._status.step(phase, detail, list(tail))
        if code != 0:
            raise UpgradeError(f"setup.sh stopped with an error (exit {code}); the log has the details")

    def _open_log(self):
        """Appends to the log in a folder only root may write, never through a link."""
        folder = self._log_path.parent
        folder.mkdir(mode=LOG_DIR_MODE, parents=True, exist_ok=True)
        info = os.lstat(folder)

        if stat.S_ISLNK(info.st_mode) or (hasattr(os, "getuid") and info.st_uid != os.getuid()):
            raise UpgradeError(f"{folder} isn't this program's own folder, so the log isn't written there")

        descriptor = os.open(self._log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NO_FOLLOW, LOG_MODE)
        return os.fdopen(descriptor, "a", encoding="utf-8")

    @staticmethod
    def _stop(process: subprocess.Popen) -> None:
        try:
            if hasattr(os, "killpg"):
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except ProcessLookupError:
            pass


class Upgrader:
    """Acts on one request: checks it, then upgrades or goes back."""

    def __init__(self, checkout: Checkout, state_dir: Path, runner: CommandRunner,
                 database: Database | None = None, min_free_bytes: int = MIN_FREE_BYTES,
                 log_path: Path = LOG_PATH, owner: CheckoutOwner | None = None) -> None:
        self._checkout = checkout
        self._state_dir = state_dir
        self._runner = runner
        self._installed = Installed(state_dir)
        self._database = database or Database(runner)
        self._min_free_bytes = min_free_bytes
        self._log_path = log_path
        self._owner = owner or CheckoutOwner(checkout.path)

    def handle(self, request: UpgradeRequest) -> None:
        installed = self._installed.load() or {}
        self._act(request, installed, installed.get("version"), self._upgrade)

    def finish(self, interrupted: InterruptedUpgrade) -> None:
        """Every step of going back can be done twice, so that one simply runs again."""
        self._act(interrupted.request, self._installed.load() or {}, interrupted.from_version, self._finish_upgrade)

    def _act(self, request: UpgradeRequest, installed: dict, from_version: str | None,
             upgrade: Callable[[Version, dict, Status], None]) -> None:
        status = Status(self._state_dir, request, from_version)

        try:
            status.step("checking")
            self._owner.check()
            if request.action == UPGRADE:
                upgrade(request.version, installed, status)
            else:
                self._go_back(installed, status)
        except Refused as exc:
            status.step("refused", str(exc))
        except UpgradeError as exc:
            status.step("failed", str(exc))

    def _upgrade(self, target: Version, installed: dict, status: Status) -> None:
        current = Version.parse(installed.get("version"))
        if current is None:
            raise Refused("this box runs a development checkout, not a release; upgrade it by hand")
        if target <= current:
            raise Refused(f"{target} isn't newer than the installed {current}")
        if installed.get("commit") != self._checkout.head():
            raise Refused("the checkout has moved since the last install; run setup.sh by hand once")
        if not self._checkout.is_clean():
            raise Refused("the checkout has local changes; upgrade it by hand")
        self._check_space()

        status.step("fetching", f"Downloading OptiGate {target}.")
        tag = target.tag()
        tag_object = self._checkout.fetch_tag(tag)

        status.step("verifying", "Checking the release's signature.")
        if self._checkout.tag_names(tag_object) != tag:
            raise UpgradeError(f"the tag fetched as {tag} names another release")
        self._checkout.verify(tag_object, self._installed.signers())
        commit = self._checkout.commit_of(tag_object)

        status.step("backing_up", "Copying the database and settings aside.")
        backup = self._fresh_backup_dir()
        self._database.back_up(backup, self._checkout.path)
        # Going back restores with the program that made this copy, not the
        # older release's, which setup.sh has installed by the time it restores.
        for source in (PROGRAM, Path(sys.modules[Version.__module__].__file__).resolve()):
            shutil.copyfile(source, backup / source.name)

        self._checkout.set_tag(tag, tag_object)
        meta = {
            "from_version": str(current),
            "from_commit": installed["commit"],
            "to_version": str(target),
            "to_commit": commit,
            "taken_at": now_iso(),
        }
        JsonFile(backup / BACKUP_META, SECRET_MODE).save(meta)
        flush_to_disk()
        self._install(target, meta, status)

    def _finish_upgrade(self, target: Version, installed: dict, status: Status) -> None:
        meta = JsonFile(self._state_dir / BACKUP_DIR / BACKUP_META).load()
        if meta is None or meta.get("to_version") != str(target):
            raise UpgradeError("the box was turned off before the upgrade changed anything; start it again")
        if not self._copy_fits(installed, meta):
            raise Refused("another version was installed by hand since, so this upgrade isn't finished")

        self._install(target, meta, status)

    def _install(self, target: Version, meta: dict, status: Status) -> None:
        """From here on an interrupted upgrade is finished at the next boot: the release is checked and copied aside."""
        self._checkout.switch_to(meta["to_commit"])
        # Only now can going back help: up to here nothing on the box changed.
        JsonFile(self._state_dir / GO_BACK_FILE).save(
            {"to_version": meta["from_version"], "from_version": meta["to_version"], "taken_at": meta["taken_at"]})
        flush_to_disk()
        Setup(self._checkout.path, self._log_path, status).run("installing", f"Installing OptiGate {target}.")
        status.step("done", f"OptiGate {target} is installed.")

    def _go_back(self, installed: dict, status: Status) -> None:
        backup = self._state_dir / BACKUP_DIR
        meta = JsonFile(backup / BACKUP_META).load()
        if meta is None or not (backup / BACKUP_DATABASE).is_file():
            raise Refused("there is no earlier version to go back to")
        commit = str(meta.get("from_commit", ""))
        if not _COMMIT.fullmatch(commit):
            raise Refused("the copy doesn't say which version it came from")
        if not self._copy_fits(installed, meta):
            raise Refused("the box has changed since the last upgrade, so its copy no longer fits")
        if _age_days(meta.get("taken_at")) > GO_BACK_DAYS:
            raise Refused(f"the copy is more than {GO_BACK_DAYS} days old; restore a backup by hand instead")
        program = backup / PROGRAM.name
        if not program.is_file():
            program = PROGRAM

        status.to_version(meta.get("from_version"))
        status.step("restoring", f"Going back to OptiGate {meta.get('from_version')}.")
        self._checkout.switch_to(commit)
        hook = shlex.join(["python3", "-E", "-s", "-B", str(program), "restore-database",
                           "--checkout", str(self._checkout.path)])
        Setup(self._checkout.path, self._log_path, status).run(
            "installing", f"Going back to OptiGate {meta.get('from_version')}.", {"OG_SETUP_BEFORE_UP": hook}
        )
        # Used once: a second go back would undo everything changed since.
        # restore-database ran from the backup folder; nothing still needs it.
        (self._state_dir / GO_BACK_FILE).unlink(missing_ok=True)
        shutil.rmtree(backup, ignore_errors=True)
        status.step("done", f"OptiGate {meta.get('from_version')} is back.")

    @staticmethod
    def _copy_fits(installed: dict, meta: dict) -> bool:
        """The new version runs, or the upgrade stopped before setup.sh ended, so the
        old one is still recorded; never once another version was installed by hand."""
        if meta.get("replaced"):
            return False

        return installed.get("commit") in (meta.get("to_commit"), meta.get("from_commit"))

    def restore_database(self) -> None:
        self._database.restore(self._state_dir / BACKUP_DIR, self._checkout.path)

    def _check_space(self) -> None:
        for place in (self._checkout.path, Path("/var/lib/docker")):
            if place.exists() and shutil.disk_usage(place).free < self._min_free_bytes:
                need = self._min_free_bytes // GIGABYTE
                raise Refused(f"less than {need} GB is free at {place}")

    def _fresh_backup_dir(self) -> Path:
        backup = self._state_dir / BACKUP_DIR
        (self._state_dir / GO_BACK_FILE).unlink(missing_ok=True)
        shutil.rmtree(backup, ignore_errors=True)
        backup.mkdir(mode=0o700)
        return backup


class Lock:
    """One upgrade at a time."""

    def __init__(self, state_dir: Path) -> None:
        self._path = state_dir / LOCK_FILE
        self._handle = None

    def acquire(self) -> None:
        import fcntl  # Linux only: here, so the tests also run on Windows.

        self._handle = open(self._path, "w")
        try:
            fcntl.flock(self._handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._handle.close()
            self._handle = None
            raise Refused("another upgrade is still running") from None

    def release(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="optigate_upgrade.py")
    parser.add_argument("command", choices=("run", "record-installed", "restore-database"))
    parser.add_argument("--checkout", required=True, type=Path)
    args = parser.parse_args(argv)

    STATE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    runner = CommandRunner()

    if args.command == "run":
        return _run(args.checkout, runner)

    try:
        checkout = Checkout(args.checkout.resolve(), runner)
        if args.command == "record-installed":
            print(json.dumps(Installed(STATE_DIR).record(checkout)))
        else:
            Upgrader(checkout, STATE_DIR, runner).restore_database()
    except (UpgradeError, OSError) as exc:
        print(f"optigate_upgrade: {exc}", file=sys.stderr)
        return 1
    return 0


def _run(checkout_path: Path, runner: CommandRunner) -> int:
    """Every outcome, refusals included, ends in status.json for the dashboard."""
    try:
        request = UpgradeRequest.take(REQUEST_DIR)
    except Refused as exc:
        Status(STATE_DIR, None, None).step("refused", str(exc))
        return 0
    interrupted = InterruptedUpgrade.find(STATE_DIR) if request is None else None
    if request is None and interrupted is None:
        return 0

    lock = Lock(STATE_DIR)
    try:
        lock.acquire()
    except Refused as exc:
        # status.json belongs to the upgrade that holds the lock.
        print(f"optigate_upgrade: not acted on: {exc}", file=sys.stderr)
        return 0

    try:
        upgrader = Upgrader(Checkout(checkout_path.resolve(), runner), STATE_DIR, runner)
        if interrupted is not None:
            request = interrupted.request
            upgrader.finish(interrupted)
        else:
            upgrader.handle(request)
    except Refused as exc:
        Status(STATE_DIR, request, None).step("refused", str(exc))
    except (UpgradeError, OSError) as exc:
        Status(STATE_DIR, request, None).step("failed", str(exc))
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
