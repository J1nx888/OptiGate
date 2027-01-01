"""The host's upgrade program (upgrade/optigate_upgrade.py, internal #749): it acts
only on a release tag signed by a key the installed version trusts, and
every outcome ends in status.json for the dashboard.

Real git repositories in a temporary folder and real SSH signing keys; the
database copy and setup.sh are stand-ins."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "upgrade"))

import optigate_upgrade as upgrade  # noqa: E402
from release_version import Version  # noqa: E402

needs_tools = pytest.mark.skipif(
    shutil.which("ssh-keygen") is None or shutil.which("bash") is None, reason="needs ssh-keygen and bash"
)

GIT = ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "core.autocrlf=false",
       "-c", "init.defaultBranch=main"]
FAKE_SETUP = 'echo "setup ran ${OG_SETUP_BEFORE_UP:-}" | tee -a setup-ran.txt\nexit "${FAKE_SETUP_EXIT:-0}"\n'
REQUEST_ID = "a" * 32


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(GIT + list(args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _key(tmp_path: Path, name: str) -> tuple[Path, str]:
    key = tmp_path / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True)
    public = (tmp_path / f"{name}.pub").read_text(encoding="utf-8").split()
    return key, f'releases@optigate namespaces="git" {public[0]} {public[1]}\n'


class Releases:
    """The public repository, and a working copy that publishes to it."""

    def __init__(self, tmp_path: Path, signers: str) -> None:
        self.origin = tmp_path / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        self.work = tmp_path / "work"
        self.work.mkdir()
        _git(self.work, "init", "-q")
        _git(self.work, "remote", "add", "origin", str(self.origin))
        self.publish("2.0.0", signers)

    def publish(self, version: str, signers: str | None = None, key: Path | None = None,
                tag_name: str | None = None) -> None:
        (self.work / "upgrade").mkdir(exist_ok=True)
        if signers is not None:
            (self.work / "upgrade" / "allowed_signers").write_text(signers, encoding="utf-8")
        (self.work / "setup.sh").write_text(FAKE_SETUP, encoding="utf-8")
        (self.work / "VERSION").write_text(version, encoding="utf-8")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-qm", f"OptiGate {version}")
        name = tag_name or f"v{version}"
        if key is None:
            _git(self.work, "tag", "-a", name, "-m", f"OptiGate {version}")
        else:
            _git(self.work, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", name,
                 "-m", f"OptiGate {version}")
        _git(self.work, "push", "-q", "origin", "HEAD:refs/heads/main", f"refs/tags/{name}")


class FakeDatabase:
    def __init__(self) -> None:
        self.restored = 0

    def back_up(self, backup_dir: Path, checkout: Path) -> None:
        (backup_dir / upgrade.BACKUP_DATABASE).write_text("copy", encoding="utf-8")

    def restore(self, backup_dir: Path, checkout: Path) -> None:
        self.restored += 1


class Box:
    """A box installed from release 2.0.0."""

    def __init__(self, tmp_path: Path, releases: Releases, folder: str = "box") -> None:
        self.checkout_path = tmp_path / folder
        subprocess.run(GIT + ["clone", "-q", "--branch", "v2.0.0", str(releases.origin), str(self.checkout_path)],
                       check=True, capture_output=True)
        self._as_root_would_have_it()
        self.state = tmp_path / "state"
        self.state.mkdir()
        self.requests = tmp_path / "requests"
        self.requests.mkdir()
        self.database = FakeDatabase()
        runner = upgrade.CommandRunner()
        self.checkout = upgrade.Checkout(self.checkout_path, runner)
        upgrade.Installed(self.state).record(self.checkout)
        self.upgrader = upgrade.Upgrader(self.checkout, self.state, runner, self.database, min_free_bytes=0,
                                         log_path=tmp_path / "log" / "upgrade.log",
                                         owner=upgrade.CheckoutOwner(self.checkout_path, top=tmp_path))

    def _as_root_would_have_it(self) -> None:
        """No group or other write, as root's umask leaves a clone (CheckoutOwner)."""
        for folder, _, files in os.walk(self.checkout_path):
            for place in [folder, *(os.path.join(folder, name) for name in files)]:
                os.chmod(place, os.stat(place).st_mode & ~upgrade.CheckoutOwner.OTHERS_WRITE)

    def ask(self, action: str = upgrade.UPGRADE, version: str | None = "2.0.1") -> dict:
        (self.requests / upgrade.REQUEST_FILE).write_text(
            json.dumps({"id": REQUEST_ID, "action": action, "version": version}), encoding="utf-8")
        request = upgrade.UpgradeRequest.take(self.requests)
        self.upgrader.handle(request)
        return self.status()

    def status(self) -> dict:
        return json.loads((self.state / upgrade.STATUS_FILE).read_text(encoding="utf-8"))

    def head_version(self) -> str:
        return (self.checkout_path / "VERSION").read_text(encoding="utf-8")


@pytest.fixture
def signed(tmp_path):
    key, signers = _key(tmp_path, "release")
    releases = Releases(tmp_path, signers)
    return key, releases


# ---- the request file ----

def test_a_request_is_read_once_and_only_its_action_and_version_count(tmp_path):
    path = tmp_path / upgrade.REQUEST_FILE
    path.write_text(json.dumps({"id": REQUEST_ID, "action": "upgrade", "version": "2.0.1",
                                "checkout": "/somewhere/else", "command": "rm -rf /"}), encoding="utf-8")
    request = upgrade.UpgradeRequest.take(tmp_path)
    assert (request.id, request.action, request.version) == (REQUEST_ID, "upgrade", Version(2, 0, 1))
    assert not path.exists()
    assert upgrade.UpgradeRequest.take(tmp_path) is None


@pytest.mark.parametrize("body, reason", [
    ("{not json", "isn't JSON"),
    ("[1, 2]", "isn't a JSON object"),
    (json.dumps({"id": "short", "action": "upgrade", "version": "2.0.1"}), "no valid id"),
    (json.dumps({"id": REQUEST_ID, "action": "install", "version": "2.0.1"}), "unknown action"),
    (json.dumps({"id": REQUEST_ID, "action": "upgrade", "version": "latest"}), "names no release version"),
    ("x" * (upgrade.MAX_REQUEST_BYTES + 1), "too large"),
], ids=["not-json", "not-object", "bad-id", "bad-action", "bad-version", "too-large"])
def test_a_bad_request_is_refused_and_removed(tmp_path, body, reason):
    (tmp_path / upgrade.REQUEST_FILE).write_text(body, encoding="utf-8")
    with pytest.raises(upgrade.Refused, match=reason):
        upgrade.UpgradeRequest.take(tmp_path)
    assert not (tmp_path / upgrade.REQUEST_FILE).exists()


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="needs symlinks")
def test_a_request_that_is_a_link_is_not_followed(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text(json.dumps({"id": REQUEST_ID, "action": "upgrade", "version": "2.0.1"}), encoding="utf-8")
    requests = tmp_path / "requests"
    requests.mkdir()
    (requests / upgrade.REQUEST_FILE).symlink_to(secret)
    with pytest.raises(upgrade.Refused, match="can't be read"):
        upgrade.UpgradeRequest.take(requests)
    assert secret.exists()


# ---- what is installed ----

@needs_tools
def test_the_installed_release_and_its_key_list_are_recorded(tmp_path, signed):
    _, releases = signed
    box = Box(tmp_path, releases)
    installed = json.loads((box.state / upgrade.INSTALLED_FILE).read_text(encoding="utf-8"))
    assert installed["version"] == "2.0.0"
    assert installed["commit"] == box.checkout.head()
    assert installed["repository"] == str(releases.origin)
    assert (box.state / upgrade.SIGNERS_FILE).read_text(encoding="utf-8").startswith("releases@optigate")


@needs_tools
def test_a_checkout_off_a_release_tag_is_a_development_checkout(tmp_path, signed):
    _, releases = signed
    box = Box(tmp_path, releases)
    (box.checkout_path / "VERSION").write_text("local", encoding="utf-8")
    _git(box.checkout_path, "commit", "-qam", "local work")
    assert upgrade.Installed(box.state).record(box.checkout)["version"] is None
    assert box.ask()["phase"] == "refused"
    assert "development checkout" in box.status()["detail"]


# ---- upgrading ----

@needs_tools
def test_a_signed_newer_release_is_installed_after_a_backup(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)

    status = box.ask()

    assert (status["phase"], status["from_version"], status["to_version"]) == ("done", "2.0.0", "2.0.1")
    assert box.head_version() == "2.0.1"
    assert (box.checkout_path / "setup-ran.txt").read_text(encoding="utf-8").strip() == "setup ran"
    assert (box.state / upgrade.BACKUP_DIR / upgrade.BACKUP_DATABASE).is_file()
    meta = json.loads((box.state / upgrade.BACKUP_DIR / upgrade.BACKUP_META).read_text(encoding="utf-8"))
    assert (meta["from_version"], meta["to_version"]) == ("2.0.0", "2.0.1")
    go_back = json.loads((box.state / upgrade.GO_BACK_FILE).read_text(encoding="utf-8"))
    assert (go_back["to_version"], go_back["from_version"]) == ("2.0.0", "2.0.1")
    # Going back restores with this program, not the older release's.
    assert (box.state / upgrade.BACKUP_DIR / "optigate_upgrade.py").is_file()
    assert (box.state / upgrade.BACKUP_DIR / "release_version.py").is_file()


@needs_tools
def test_an_unsigned_release_is_not_installed(tmp_path, signed):
    _, releases = signed
    releases.publish("2.0.1")
    box = Box(tmp_path, releases)

    status = box.ask()

    assert status["phase"] == "failed"
    assert "isn't signed by OptiGate's release key" in status["detail"]
    assert box.head_version() == "2.0.0"
    assert not (box.checkout_path / "setup-ran.txt").exists()


@needs_tools
def test_a_release_signed_by_another_key_is_not_installed(tmp_path, signed):
    _, releases = signed
    other, other_signers = _key(tmp_path, "other")
    # The release itself even lists the other key: only the installed list counts.
    releases.publish("2.0.1", signers=other_signers, key=other)
    box = Box(tmp_path, releases)

    status = box.ask()

    assert status["phase"] == "failed"
    assert "isn't signed by OptiGate's release key" in status["detail"]
    assert box.head_version() == "2.0.0"


@needs_tools
def test_a_pgp_signature_is_refused_whatever_roots_gpg_says_gh823(tmp_path, signed, monkeypatch):
    """git picks the program by the signature's kind, not by gpg.format."""
    _, releases = signed
    trusting = tmp_path / "gpg"
    trusting.write_text("#!/bin/sh\ncat > /dev/null\nprintf '[GNUPG:] %s\\n' NEWSIG 'GOODSIG 0 someone' TRUST_ULTIMATE\n",
                        encoding="utf-8", newline="\n")
    trusting.chmod(0o755)
    config = tmp_path / "gitconfig"
    config.write_text(f'[gpg]\n\tprogram = "{trusting.as_posix()}"\n', encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))

    releases.publish("2.0.1")
    body = _git(releases.work, "cat-file", "tag", "v2.0.1")
    body += "\n-----BEGIN PGP SIGNATURE-----\n\nAAAA\n-----END PGP SIGNATURE-----\n"
    tag = subprocess.run([*GIT, "hash-object", "-t", "tag", "-w", "--stdin"], cwd=releases.work, check=True,
                         input=body.encode(), capture_output=True).stdout.decode().strip()
    _git(releases.work, "update-ref", "refs/tags/v2.0.1", tag)
    _git(releases.work, "push", "-q", "-f", "origin", "refs/tags/v2.0.1")
    _git(releases.work, "verify-tag", "v2.0.1")  # plain git takes it

    status = Box(tmp_path, releases).ask()

    assert status["phase"] == "failed"
    assert "isn't signed by OptiGate's release key" in status["detail"]


@needs_tools
def test_a_signed_tag_moved_to_another_name_is_not_installed(tmp_path, signed):
    """A signed 2.0.1 tag object pushed again as v2.0.5 still names v2.0.1 inside."""
    key, releases = signed
    releases.publish("2.0.1", key=key)
    tag_object = _git(releases.work, "rev-parse", "refs/tags/v2.0.1")
    _git(releases.work, "push", "-q", "origin", f"{tag_object}:refs/tags/v2.0.5")
    box = Box(tmp_path, releases)

    status = box.ask(version="2.0.5")

    assert status["phase"] == "failed"
    assert "names another release" in status["detail"]


@needs_tools
@pytest.mark.parametrize("version, reason", [("2.0.0", "isn't newer"), ("1.9.9", "isn't newer")],
                         ids=["same", "older"])
def test_only_a_newer_release_is_installed(tmp_path, signed, version, reason):
    _, releases = signed
    box = Box(tmp_path, releases)
    status = box.ask(version=version)
    assert status["phase"] == "refused" and reason in status["detail"]


@needs_tools
def test_a_checkout_with_local_changes_or_moved_by_hand_is_left_alone(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)

    (box.checkout_path / "VERSION").write_text("edited", encoding="utf-8")
    assert "local changes" in box.ask()["detail"]

    _git(box.checkout_path, "checkout", "-q", "--", "VERSION")
    _git(box.checkout_path, "-c", "advice.detachedHead=false", "checkout", "-q", "v2.0.1")
    assert "moved since the last install" in box.ask()["detail"]


@needs_tools
def test_too_little_space_is_refused_before_anything_is_fetched(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    box.upgrader._min_free_bytes = 1 << 60

    status = box.ask()

    assert status["phase"] == "refused" and "GB is free" in status["detail"]
    assert _git(box.checkout_path, "for-each-ref", upgrade.UPGRADE_REF_PREFIX) == ""


@needs_tools
def test_a_failed_setup_is_reported_and_can_be_undone(tmp_path, signed, monkeypatch):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    monkeypatch.setenv("FAKE_SETUP_EXIT", "3")

    status = box.ask()

    assert status["phase"] == "failed" and "exit 3" in status["detail"]
    assert [line.strip() for line in status["log_tail"]] == ["setup ran"]
    assert (box.state / upgrade.GO_BACK_FILE).is_file()

    monkeypatch.setenv("FAKE_SETUP_EXIT", "0")
    back = box.ask(action=upgrade.GO_BACK, version=None)

    assert (back["phase"], back["action"], back["to_version"]) == ("done", "go_back", "2.0.0")
    assert box.head_version() == "2.0.0"
    assert "restore-database" in (box.checkout_path / "setup-ran.txt").read_text(encoding="utf-8")


# ---- going back ----

@needs_tools
def test_going_back_restores_the_old_release_once(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)

    back = box.ask(action=upgrade.GO_BACK, version=None)

    assert back["phase"] == "done" and box.head_version() == "2.0.0"
    assert not (box.state / upgrade.BACKUP_DIR).exists()
    assert not (box.state / upgrade.GO_BACK_FILE).exists()
    upgrade.Installed(box.state).record(box.checkout)
    again = box.ask(action=upgrade.GO_BACK, version=None)
    assert again["phase"] == "refused" and "no earlier version" in again["detail"]


@needs_tools
def test_going_back_runs_the_restore_from_the_backups_own_program(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)
    copied = box.state / upgrade.BACKUP_DIR / "optigate_upgrade.py"

    box.ask(action=upgrade.GO_BACK, version=None)

    ran = (box.checkout_path / "setup-ran.txt").read_text(encoding="utf-8")
    assert str(copied) in ran and "restore-database" in ran


@needs_tools
def test_a_copy_older_than_a_week_is_not_put_back(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)
    meta_path = box.state / upgrade.BACKUP_DIR / upgrade.BACKUP_META
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta_path.write_text(json.dumps(dict(meta, taken_at="2020-01-01T00:00:00Z")), encoding="utf-8")

    status = box.ask(action=upgrade.GO_BACK, version=None)

    assert status["phase"] == "refused" and "days old" in status["detail"]
    assert box.head_version() == "2.0.1"


class FakeDocker:
    """docker as the restore sees it: one project, two running containers;
    the copy itself fails when told to."""

    def __init__(self, copy_fails: bool) -> None:
        self.copy_fails = copy_fails
        self.calls: list[list[str]] = []

    def run(self, args, *, cwd=None, timeout=None, env=None) -> str:
        self.calls.append(args)
        if args[:2] == ["docker", "inspect"]:
            return "optigate\n" if "project" in args[3] else "optigate-dashboard:latest\n"
        if args[:2] == ["docker", "ps"]:
            return "aaa\nbbb\n"
        if args[:2] == ["docker", "run"] and self.copy_fails:
            raise upgrade.UpgradeError("docker run failed: no such image")
        return ""


@pytest.mark.parametrize("copy_fails", [False, True], ids=["copied", "copy-fails"])
def test_a_failed_restore_starts_the_stopped_containers_again(tmp_path, copy_fails):
    docker = FakeDocker(copy_fails)
    database = upgrade.Database(docker)
    if copy_fails:
        with pytest.raises(upgrade.UpgradeError):
            database.restore(tmp_path, tmp_path)
    else:
        database.restore(tmp_path, tmp_path)
    commands = [call[:2] + call[2:3] for call in docker.calls if call[1] in ("stop", "start")]
    assert commands == ([["docker", "stop", "aaa"], ["docker", "start", "aaa"]] if copy_fails
                        else [["docker", "stop", "aaa"]])


@pytest.mark.skipif(os.name == "nt", reason="fcntl is Linux only")
def test_a_request_while_another_upgrade_holds_the_lock_leaves_its_status_alone(tmp_path, monkeypatch):
    state = tmp_path / "state"
    requests = tmp_path / "requests"
    state.mkdir()
    requests.mkdir()
    monkeypatch.setattr(upgrade, "STATE_DIR", state)
    monkeypatch.setattr(upgrade, "REQUEST_DIR", requests)
    (state / upgrade.STATUS_FILE).write_text('{"phase": "installing"}', encoding="utf-8")
    (requests / upgrade.REQUEST_FILE).write_text(
        json.dumps({"id": REQUEST_ID, "action": "upgrade", "version": "2.0.1"}), encoding="utf-8")
    held = upgrade.Lock(state)
    held.acquire()
    try:
        assert upgrade.main(["run", "--checkout", str(tmp_path)]) == 0
    finally:
        held.release()
    assert json.loads((state / upgrade.STATUS_FILE).read_text(encoding="utf-8")) == {"phase": "installing"}


@needs_tools
def test_going_back_needs_a_copy_that_fits(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    releases.publish("2.0.2", key=key)
    box = Box(tmp_path, releases)
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)
    meta_path = box.state / upgrade.BACKUP_DIR / upgrade.BACKUP_META
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta_path.write_text(json.dumps(dict(meta, to_commit="0" * 40)), encoding="utf-8")

    status = box.ask(action=upgrade.GO_BACK, version=None)

    assert status["phase"] == "refused" and "no longer fits" in status["detail"]


@needs_tools
def test_an_upgrade_that_stops_before_installing_offers_no_go_back(tmp_path, signed):
    _, releases = signed
    releases.publish("2.0.1")
    box = Box(tmp_path, releases)

    assert box.ask()["phase"] == "failed"

    assert not (box.state / upgrade.GO_BACK_FILE).exists()
    back = box.ask(action=upgrade.GO_BACK, version=None)
    assert back["phase"] == "refused" and "no earlier version" in back["detail"]
    assert box.database.restored == 0


@needs_tools
def test_a_box_put_back_by_hand_is_not_offered_the_old_copy(tmp_path, signed):
    """Going back would replace everything changed since with the copy."""
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)
    assert (box.state / upgrade.GO_BACK_FILE).is_file()

    _git(box.checkout_path, "-c", "advice.detachedHead=false", "checkout", "-q", "v2.0.0")
    upgrade.Installed(box.state).record(box.checkout)

    assert not (box.state / upgrade.GO_BACK_FILE).exists()
    back = box.ask(action=upgrade.GO_BACK, version=None)
    assert back["phase"] == "refused" and "no longer fits" in back["detail"]


@needs_tools
def test_going_back_works_from_a_checkout_whose_path_has_spaces(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases, folder="my box")
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)

    back = box.ask(action=upgrade.GO_BACK, version=None)

    assert back["phase"] == "done"
    ran = (box.checkout_path / "setup-ran.txt").read_text(encoding="utf-8")
    assert f"--checkout '{box.checkout_path}'" in ran


# ---- finishing an upgrade the box was turned off in the middle of (internal #823) ----

class PowerCut(BaseException):
    """Ends the program where it stands, as no `except` in it may."""


def _cut(*_args, **_kwargs):
    raise PowerCut


def _run_at_boot(box: Box, monkeypatch) -> dict:
    monkeypatch.undo()
    interrupted = upgrade.InterruptedUpgrade.find(box.state)
    assert interrupted is not None
    box.upgrader.finish(interrupted)
    assert upgrade.InterruptedUpgrade.find(box.state) is None
    return box.status()


@needs_tools
@pytest.mark.parametrize("owner,step", [(upgrade.Checkout, "switch_to"), (upgrade.Setup, "run")],
                         ids=["checkout", "setup"])
def test_an_upgrade_cut_short_is_finished(tmp_path, signed, monkeypatch, owner, step):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    monkeypatch.setattr(owner, step, _cut)
    with pytest.raises(PowerCut):
        box.ask()

    status = _run_at_boot(box, monkeypatch)

    assert (status["phase"], status["from_version"], status["to_version"]) == ("done", "2.0.0", "2.0.1")
    assert status["request_id"] == REQUEST_ID
    assert box.head_version() == "2.0.1"
    assert (box.checkout_path / "setup-ran.txt").is_file()
    assert (box.state / upgrade.GO_BACK_FILE).is_file()


@needs_tools
def test_an_upgrade_cut_short_is_dropped_once_another_version_was_installed_by_hand(tmp_path, signed, monkeypatch):
    """It would put the older release on the newer one's database."""
    key, releases = signed
    releases.publish("2.0.1", key=key)
    releases.publish("2.0.2", key=key)
    box = Box(tmp_path, releases)
    monkeypatch.setattr(upgrade.Setup, "run", _cut)
    with pytest.raises(PowerCut):
        box.ask()
    _git(box.checkout_path, "fetch", "-q", "--tags", "origin")
    _git(box.checkout_path, "-c", "advice.detachedHead=false", "checkout", "-q", "v2.0.2")
    upgrade.Installed(box.state).record(box.checkout)

    status = _run_at_boot(box, monkeypatch)

    assert status["phase"] == "refused" and "installed by hand" in status["detail"]
    assert box.head_version() == "2.0.2"
    assert not (box.checkout_path / "setup-ran.txt").exists()


@needs_tools
@pytest.mark.parametrize("copied_before", [False, True], ids=["first upgrade", "after an earlier one"])
def test_an_upgrade_cut_short_before_it_changed_anything_says_so(tmp_path, signed, monkeypatch, copied_before):
    """The copy an earlier upgrade left behind must not be taken for this one's."""
    key, releases = signed
    releases.publish("2.0.1", key=key)
    releases.publish("2.0.2", key=key)
    box = Box(tmp_path, releases)
    if copied_before:
        box.ask()
        upgrade.Installed(box.state).record(box.checkout)
    before = box.head_version()
    monkeypatch.setattr(upgrade.Checkout, "verify", _cut)
    with pytest.raises(PowerCut):
        box.ask(version="2.0.2")

    status = _run_at_boot(box, monkeypatch)

    assert status["phase"] == "failed" and "before the upgrade changed anything" in status["detail"]
    assert box.head_version() == before


@needs_tools
def test_going_back_cut_short_is_finished(tmp_path, signed, monkeypatch):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    box.ask()
    upgrade.Installed(box.state).record(box.checkout)
    monkeypatch.setattr(upgrade.Setup, "run", _cut)
    with pytest.raises(PowerCut):
        box.ask(action=upgrade.GO_BACK, version=None)

    status = _run_at_boot(box, monkeypatch)

    assert (status["phase"], status["action"], status["to_version"]) == ("done", "go_back", "2.0.0")
    assert box.head_version() == "2.0.0"
    assert "restore-database" in (box.checkout_path / "setup-ran.txt").read_text(encoding="utf-8")


@needs_tools
@pytest.mark.parametrize("phase,finished", [("installing", True), ("done", False), ("failed", False)])
def test_run_finishes_only_an_upgrade_that_never_ended(tmp_path, signed, monkeypatch, phase, finished):
    _, releases = signed
    box = Box(tmp_path, releases)
    monkeypatch.setattr(upgrade, "STATE_DIR", box.state)
    monkeypatch.setattr(upgrade, "REQUEST_DIR", box.requests)
    monkeypatch.setattr(upgrade.Lock, "acquire", lambda self: None)
    seen = []
    monkeypatch.setattr(upgrade.Upgrader, "finish", lambda self, interrupted: seen.append(interrupted.request.id))
    (box.state / upgrade.STATUS_FILE).write_text(json.dumps(
        {"request_id": REQUEST_ID, "action": "upgrade", "from_version": "2.0.0", "to_version": "2.0.1",
         "phase": phase}), encoding="utf-8")

    assert upgrade.main(["run", "--checkout", str(box.checkout_path)]) == 0
    assert seen == ([REQUEST_ID] if finished else [])


@needs_tools
def test_a_request_goes_before_an_upgrade_that_never_ended(tmp_path, signed, monkeypatch):
    """Going back is what the admin asks for when an upgrade got stuck."""
    _, releases = signed
    box = Box(tmp_path, releases)
    monkeypatch.setattr(upgrade, "STATE_DIR", box.state)
    monkeypatch.setattr(upgrade, "REQUEST_DIR", box.requests)
    monkeypatch.setattr(upgrade.Lock, "acquire", lambda self: None)
    seen = []
    monkeypatch.setattr(upgrade.Upgrader, "handle", lambda self, request: seen.append(request.action))
    (box.state / upgrade.STATUS_FILE).write_text(json.dumps(
        {"request_id": "b" * 32, "action": "upgrade", "to_version": "2.0.1", "phase": "installing"}), encoding="utf-8")
    (box.requests / upgrade.REQUEST_FILE).write_text(
        json.dumps({"id": REQUEST_ID, "action": upgrade.GO_BACK}), encoding="utf-8")

    assert upgrade.main(["run", "--checkout", str(box.checkout_path)]) == 0
    assert seen == [upgrade.GO_BACK]


def test_the_service_also_runs_at_boot():
    unit = (REPO / "upgrade" / "optigate-upgrade.service").read_text(encoding="utf-8")
    assert "WantedBy=multi-user.target" in unit
    assert "systemctl enable optigate-upgrade.service &&" in (REPO / "setup.sh").read_text(encoding="utf-8")


# ---- the command line ----

@needs_tools
def test_run_without_a_request_does_nothing(tmp_path, signed, monkeypatch):
    _, releases = signed
    box = Box(tmp_path, releases)
    monkeypatch.setattr(upgrade, "STATE_DIR", box.state)
    monkeypatch.setattr(upgrade, "REQUEST_DIR", box.requests)
    assert upgrade.main(["run", "--checkout", str(box.checkout_path)]) == 0
    assert not (box.state / upgrade.STATUS_FILE).exists()


@needs_tools
def test_run_writes_a_refusal_for_a_bad_request(tmp_path, signed, monkeypatch):
    _, releases = signed
    box = Box(tmp_path, releases)
    monkeypatch.setattr(upgrade, "STATE_DIR", box.state)
    monkeypatch.setattr(upgrade, "REQUEST_DIR", box.requests)
    (box.requests / upgrade.REQUEST_FILE).write_text("nonsense", encoding="utf-8")
    assert upgrade.main(["run", "--checkout", str(box.checkout_path)]) == 0
    assert box.status()["phase"] == "refused"


class OldGit:
    """git as an older host has it: too old to check SSH signatures."""

    def run(self, args, *, cwd=None, timeout=None, env=None) -> str:
        return "git version 2.30.2\n"


def test_a_git_too_old_to_check_signatures_says_so(tmp_path):
    (tmp_path / ".git").mkdir()
    signers = tmp_path / "allowed_signers"
    signers.write_text('releases@optigate namespaces="git" ssh-ed25519 AAAA\n', encoding="utf-8")
    checkout = upgrade.Checkout(tmp_path, OldGit())
    with pytest.raises(upgrade.UpgradeError, match="too old .* 2.30, OptiGate needs 2.34"):
        checkout.verify("0" * 40, signers)


@needs_tools
def test_a_user_name_or_token_in_the_origin_is_not_recorded(tmp_path, signed):
    _, releases = signed
    box = Box(tmp_path, releases)
    _git(box.checkout_path, "remote", "set-url", "origin", "https://someone:secret@github.com/owner/repo.git")
    recorded = upgrade.Installed(box.state).record(box.checkout)
    assert recorded["repository"] == "https://github.com/owner/repo.git"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_request_that_isnt_a_plain_file_is_refused(tmp_path):
    os.mkfifo(tmp_path / upgrade.REQUEST_FILE)
    with pytest.raises(upgrade.Refused, match="isn't a plain file"):
        upgrade.UpgradeRequest.take(tmp_path)
    assert not (tmp_path / upgrade.REQUEST_FILE).exists()


@needs_tools
@pytest.mark.skipif(not hasattr(os, "getuid"), reason="file owners are Linux only")
def test_a_checkout_others_can_change_is_not_upgraded(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    os.chmod(box.checkout_path / "setup.sh", 0o664)

    status = box.ask()

    assert status["phase"] == "refused" and "can be changed by another account" in status["detail"]
    assert box.head_version() == "2.0.0"


@needs_tools
@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_a_key_list_that_is_a_link_is_not_copied(tmp_path, signed):
    _, releases = signed
    box = Box(tmp_path, releases)
    secret = tmp_path / "secret"
    secret.write_text("not for the dashboard", encoding="utf-8")
    signers = box.checkout_path / "upgrade" / "allowed_signers"
    signers.unlink()
    signers.symlink_to(secret)

    with pytest.raises(OSError):
        upgrade.Installed(box.state).record(box.checkout)
    assert "not for the dashboard" not in (box.state / upgrade.SIGNERS_FILE).read_text(encoding="utf-8")


@needs_tools
@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_the_log_is_never_written_through_a_linked_folder(tmp_path, signed):
    key, releases = signed
    releases.publish("2.0.1", key=key)
    box = Box(tmp_path, releases)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "log").symlink_to(elsewhere)

    status = box.ask()

    assert status["phase"] == "failed" and "isn't this program's own folder" in status["detail"]
    assert not (elsewhere / "upgrade.log").exists()


def test_record_installed_outside_a_checkout_fails_with_one_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(upgrade, "STATE_DIR", tmp_path / "state")
    assert upgrade.main(["record-installed", "--checkout", str(tmp_path)]) == 1
    assert capsys.readouterr().err.strip().endswith("isn't a git checkout")


def test_release_version_tags():
    assert Version.from_tag("v2.0.1") == Version(2, 0, 1)
    assert Version(2, 0, 1).tag() == "v2.0.1"
    assert Version.from_tag("2.0.1") is None and Version.from_tag("v2.0") is None
    assert Version(2, 0, 10) > Version(2, 0, 9)
