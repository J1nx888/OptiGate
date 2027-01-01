"""install.sh: the one-line installer (curl -fsSL .../install.sh | sudo bash).

The functional tests run it against a real git repository made in a
temporary directory, whose setup.sh only records that it ran and what it
read on stdin, with fake `uname`, `id`, `docker`, `curl`, `apt-get` and
`systemctl` first on PATH, so nothing on this machine is touched."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
INSTALL = REPO / "install.sh"

needs_tools = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None,
                                 reason="needs bash and git")

FAKE_SETUP = r'''#!/usr/bin/env bash
read -r answer || answer="<eof>"
echo "setup locked=${OG_SETUP_LOCKED:-}" >> "$FAKE_LOG"
echo "setup ran in $(pwd) answer=$answer" >> "$FAKE_LOG"
exit "${FAKE_SETUP_EXIT:-0}"
'''

FAKES = {
    "uname": 'echo "${FAKE_OS:-Linux}"',
    "id": 'echo "${FAKE_UID:-0}"',
    # Docker works unless FAKE_NO_DOCKER is set; then only once the fake
    # install script below has run.
    "docker": r'''echo "docker $*" >> "$FAKE_LOG"
[ -z "${FAKE_NO_DOCKER:-}" ] || [ -e "$FAKE_DIR/docker-installed" ] || exit 1
exit 0''',
    # Only Docker's install script is downloaded.
    "curl": r'''echo "curl $*" >> "$FAKE_LOG"
out=""; while [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done
printf '%s\n' 'echo "docker install script ran" >> "$FAKE_LOG"; touch "$FAKE_DIR/docker-installed"' > "$out"''',
    "apt-get": 'echo "apt-get $*" >> "$FAKE_LOG"',
    "systemctl": 'echo "systemctl $*" >> "$FAKE_LOG"',
}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def source(tmp_path) -> Path:
    """A repository with a v1.0.0 tag and one commit after it on main."""
    src = tmp_path / "src"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main")
    (src / "setup.sh").write_text(FAKE_SETUP)
    (src / "VERSION").write_text("1.0.0\n")
    _git(src, "add", ".")
    _git(src, "commit", "-q", "-m", "one")
    _git(src, "tag", "v1.0.0")
    (src / "VERSION").write_text("1.1.0\n")
    _git(src, "commit", "-q", "-am", "two")
    return src


def _run(tmp_path: Path, source: Path, tty: str | None = "hello\n", **env):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    for name, body in FAKES.items():
        (fake / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
        (fake / name).chmod(0o755)
    log = tmp_path / "log"
    log.write_text("")
    if tty is None:
        tty_path = tmp_path / "no-such-tty"
    else:
        tty_path = tmp_path / "tty"
        tty_path.write_text(tty)
    variables = {
        "FAKE_LOG": log, "FAKE_DIR": tmp_path, "OPTIGATE_REPO": source,
        "OPTIGATE_DIR": tmp_path / "opt" / "optigate", "OG_INSTALL_TTY": tty_path,
        "OG_DOCKER_SCRIPT_URL": "https://docker.example/install", "OG_SETUP_LOCK": tmp_path / "setup.lock", **env,
    }
    exports = " ".join(f'{k}="{v}"' for k, v in variables.items())
    # The way it's really run: the script arrives on stdin.
    cmd = f'export PATH="{fake}:$PATH" {exports}; bash'
    result = subprocess.run(["bash", "-c", cmd], input=INSTALL.read_bytes(), capture_output=True)
    return (result.returncode, result.stdout.decode() + result.stderr.decode(), log.read_text())


def _version(tmp_path: Path) -> str:
    return (tmp_path / "opt" / "optigate" / "VERSION").read_text().strip()


@needs_tools
def test_a_fresh_install_clones_and_runs_setup_on_the_terminal(tmp_path, source):
    code, out, log = _run(tmp_path, source)
    assert code == 0, out
    assert _version(tmp_path) == "1.1.0"
    # setup.sh's questions are answered on the terminal, not from the pipe.
    assert f"setup ran in {tmp_path / 'opt' / 'optigate'} answer=hello" in log
    assert "Docker and its compose plugin: found." in out
    assert "docker install script ran" not in log


@needs_tools
def test_running_it_again_upgrades_and_keeps_env(tmp_path, source):
    assert _run(tmp_path, source)[0] == 0
    checkout = tmp_path / "opt" / "optigate"
    (checkout / ".env").write_text("DASHBOARD_USER='me'\n")
    (source / "VERSION").write_text("1.2.0\n")
    _git(source, "commit", "-q", "-am", "three")
    code, out, log = _run(tmp_path, source)
    assert code == 0, out
    assert "Updating the checkout" in out and _version(tmp_path) == "1.2.0"
    assert (checkout / ".env").read_text() == "DASHBOARD_USER='me'\n"
    assert "setup ran" in log


@needs_tools
def test_local_changes_stop_an_upgrade_before_setup(tmp_path, source):
    assert _run(tmp_path, source)[0] == 0
    (tmp_path / "opt" / "optigate" / "VERSION").write_text("edited\n")
    code, out, log = _run(tmp_path, source)
    assert code == 1
    assert "has local changes" in out and "setup ran" not in log


@needs_tools
def test_a_release_tag_can_be_chosen(tmp_path, source):
    code, out, _ = _run(tmp_path, source, OPTIGATE_REF="v1.0.0")
    assert code == 0, out
    assert _version(tmp_path) == "1.0.0"
    # And back to the latest release (the default branch) on the next run.
    code, out, _ = _run(tmp_path, source)
    assert code == 0, out
    assert _version(tmp_path) == "1.1.0"


@needs_tools
def test_an_unknown_ref_is_refused(tmp_path, source):
    code, out, log = _run(tmp_path, source, OPTIGATE_REF="v9.9.9")
    assert code == 1 and "no release or branch called 'v9.9.9'" in out
    assert "setup ran" not in log


@needs_tools
def test_a_directory_that_is_not_a_checkout_is_left_alone(tmp_path, source):
    target = tmp_path / "opt" / "optigate"
    target.mkdir(parents=True)
    (target / "mine.txt").write_text("keep")
    code, out, _ = _run(tmp_path, source)
    assert code == 1 and "isn't an OptiGate checkout" in out
    assert (target / "mine.txt").read_text() == "keep"


@needs_tools
@pytest.mark.parametrize("env, message", [
    ({"FAKE_UID": "1000"}, "run it as root"),
    ({"FAKE_OS": "Darwin"}, "runs on a Linux machine"),
])
def test_root_and_linux_are_required(tmp_path, source, env, message):
    code, out, log = _run(tmp_path, source, **env)
    assert code == 1 and message in out
    assert not (tmp_path / "opt").exists() and "docker" not in log


@needs_tools
def test_docker_is_installed_after_asking(tmp_path, source):
    code, out, log = _run(tmp_path, source, tty="y\n", FAKE_NO_DOCKER=1)
    assert code == 0, out
    assert "without the 'docker compose' plugin" in out
    assert "curl -fsSL https://docker.example/install -o" in log
    assert "docker install script ran" in log and "setup ran" in log


@needs_tools
def test_declining_docker_stops_the_install(tmp_path, source):
    code, out, log = _run(tmp_path, source, tty="n\n", FAKE_NO_DOCKER=1)
    assert code == 1 and "needs Docker Engine" in out
    assert "curl" not in log and not (tmp_path / "opt").exists()


@needs_tools
def test_without_a_terminal_docker_needs_an_explicit_yes(tmp_path, source):
    code, out, log = _run(tmp_path, source, tty=None, FAKE_NO_DOCKER=1)
    assert code == 1 and "OPTIGATE_INSTALL_DOCKER=yes" in out
    assert "curl" not in log


@needs_tools
def test_without_a_terminal_setup_takes_its_defaults(tmp_path, source):
    code, out, log = _run(tmp_path, source, tty=None, FAKE_NO_DOCKER=1, OPTIGATE_INSTALL_DOCKER="yes")
    assert code == 0, out
    assert "docker install script ran" in log
    assert "answer=<eof>" in log and "it takes every default" in out


@needs_tools
def test_a_failed_setup_fails_the_install(tmp_path, source):
    code, out, _ = _run(tmp_path, source, FAKE_SETUP_EXIT="3")
    assert code == 3
    assert "To upgrade, run the same install command" in out


def test_a_download_cut_off_part_way_runs_nothing():
    """Everything is inside functions; the last line calls main."""
    lines = [line for line in INSTALL.read_text().splitlines() if line.strip()]
    assert lines[-1] == 'main "$@"'
    top_level_calls = [line for line in lines[:-1]
                       if not line.startswith((" ", "\t", "#", "}"))
                       and "()" not in line and "=" not in line.split()[0]
                       and not line.startswith("set -euo pipefail")]
    assert top_level_calls == []


@needs_tools
def test_install_is_valid_bash():
    assert subprocess.run(["bash", "-n", str(INSTALL)]).returncode == 0


@needs_tools
@pytest.mark.skipif(shutil.which("flock") is None, reason="needs flock")
def test_a_setup_already_running_stops_it_before_the_checkout_is_touched(tmp_path, source):
    """A dashboard upgrade and an install at once would both change the checkout (setup.sh review)."""
    lock = tmp_path / "setup.lock"
    holder = subprocess.Popen(["flock", str(lock), "sleep", "30"])
    try:
        subprocess.run(["bash", "-c", f'until ! flock -n "{lock.as_posix()}" true; do sleep 0.1; done'], timeout=10)
        code, out, log = _run(tmp_path, source)
    finally:
        holder.kill()
    assert code == 1
    assert "already running" in out
    assert "setup ran" not in log
    assert not (tmp_path / "opt" / "optigate").exists()


@needs_tools
@pytest.mark.skipif(shutil.which("flock") is None, reason="needs flock")
def test_setup_runs_under_the_installer_lock(tmp_path, source):
    code, out, log = _run(tmp_path, source)
    assert code == 0, out
    assert "setup locked=1" in log
