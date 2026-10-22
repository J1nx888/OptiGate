"""setup.sh (internal #136): a fresh install is fully set up by the script, and it
stays that way -- every host-level piece in the repo is installed by it, every
compose variable is documented, the firewall ports match what interception
redirects to, and a run checks its own end state.

The functional tests run setup.sh from a temporary copy with fake `docker`,
`ip`, `uname`, `id`, `systemctl`, `ufw`, `curl`... first on PATH, so nothing
on this machine is touched."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SETUP = (REPO / "setup.sh").read_text(encoding="utf-8")

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


# ---- static coverage: nothing host-level is left out of the installer ----

def _repo_files(pattern: str) -> list[Path]:
    skip = {".git", "node_modules", "tests", ".claude"}
    return [p for p in REPO.rglob(pattern) if not skip & set(p.relative_to(REPO).parts)]


def test_every_systemd_unit_and_sysusers_file_is_installed():
    units = _repo_files("*.service") + _repo_files("*.sysusers.conf")
    assert units, "expected host units in the repo"
    for unit in units:
        rel = unit.relative_to(REPO).as_posix()
        assert re.search(rf"install (-D )?-m 644 {re.escape(rel)} ", SETUP), f"setup.sh doesn't install {rel}"
        if unit.suffix == ".service":
            assert f"systemctl enable --now {unit.name}" in SETUP, f"setup.sh doesn't enable {unit.name}"


def test_every_script_a_unit_runs_is_installed_where_the_unit_looks():
    for unit in _repo_files("*.service"):
        for target in re.findall(r"/usr/local/bin/([\w.-]+)", unit.read_text(encoding="utf-8")):
            sources = [p for p in _repo_files(target) if p.is_file()]
            assert len(sources) == 1, f"{unit.name} runs {target}, found {sources}"
            rel = sources[0].relative_to(REPO).as_posix()
            assert f"install -m 755 {rel} /usr/local/bin/{target}" in SETUP


def test_every_sysctl_and_module_drop_in_is_installed():
    assert "for f in conntrack-tuning/*.conf; do" in SETUP
    assert list((REPO / "conntrack-tuning").glob("*.conf"))
    for conf in (REPO / "conntrack-tuning" / "modules-load").glob("*.conf"):
        assert f"/etc/modules-load.d/{conf.name}" in SETUP


def _compose_vars() -> dict[str, str]:
    text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    return dict(re.findall(r"\$\{([A-Z_]+):?-([^}]*)\}", text))


def test_every_compose_variable_is_documented_in_env_example():
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^([A-Z_]+)=", example, re.M))
    assert set(_compose_vars()) - documented == set()


def test_household_time_zone_has_no_compose_fallback():
    """A fallback would always seed household_time_zone, so Settings'
    browser time-zone detect could never run (internal #163)."""
    assert _compose_vars()["HOUSEHOLD_TIME_ZONE"] == ""


# Blank by default and fine that way (optional features).
OPTIONAL_BLANK = {"ADGUARD_SKIP_EXTRA_BLOCKLISTS"}


def test_every_variable_without_a_default_is_written_by_setup():
    heredoc = SETUP.split("cat > .env << EOF", 1)[1].split("\nEOF", 1)[0]
    written = set(re.findall(r"^([A-Z_]+)=", heredoc, re.M))
    blank = {name for name, default in _compose_vars().items() if default == ""}
    assert blank - written - OPTIONAL_BLANK == set()
    assert {"ARP_WORKER_IFACE", "GATEWAY_IP", "GATEWAY_MAC", "HOUSEHOLD_TIME_ZONE"} <= written


def _lan_ports(tmp_path, env: str) -> dict[str, list[str]]:
    (tmp_path / ".env").write_text(env, encoding="utf-8")
    out = _source(tmp_path, "lan_ports")
    return {line.split()[0]: line.split()[1].split(",") for line in out.splitlines()}


@needs_bash
def test_firewall_ports_cover_every_port_devices_are_sent_to(tmp_path):
    adapter = (REPO / "phase3" / "nftables-manager" / "internal" / "nft" / "knftables_adapter.go").read_text(encoding="utf-8")
    redirected = set(re.findall(r"redirect to :(\d+)", adapter))
    dashboard = (REPO / "dashboard" / "dashboard.py").read_text(encoding="utf-8")
    served = set(re.findall(r'host="0\.0\.0\.0", port=(\d+)', dashboard))
    assert {"3129", "3130", "3131"} <= redirected and {"80", "3131"} <= served
    ports = _lan_ports(tmp_path, "DASHBOARD_BIND='0.0.0.0'\n")
    assert redirected | served | {"5354", "8787"} <= set(ports["tcp"])
    assert ports["udp"] == ["5354"]


@needs_bash
def test_firewall_ports_follow_env(tmp_path):
    ports = _lan_ports(tmp_path, "DASHBOARD_BIND='127.0.0.1'\nADGUARD_DNS_PORT='5399'\n")
    assert "8787" not in ports["tcp"] and "5399" in ports["tcp"] and ports["udp"] == ["5399"]


# ---- helpers, sourced ----

def _source(tmp_path, body: str) -> str:
    shutil.copy(REPO / "setup.sh", tmp_path / "setup.sh")
    cmd = f'cd "{tmp_path.as_posix()}" && export OG_SETUP_LIB=1 && source ./setup.sh && {body}'
    result = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@needs_bash
def test_env_value_strips_quotes_and_env_fill_never_overwrites(tmp_path):
    (tmp_path / ".env").write_text("A='x y'\nB=\"q\"\nC=''\nD=plain\n", encoding="utf-8")
    out = _source(tmp_path, 'env_value A; env_value B; env_value D; '
                            'env_fill C new && echo filled; env_fill A other || echo kept; '
                            'env_fill E added && echo appended; env_fill F "" || echo empty; cat .env')
    assert out.splitlines()[:6] == ["x y", "q", "plain", "filled", "kept", "appended"]
    assert "empty" in out
    env = (tmp_path / ".env").read_text()
    assert "A='x y'" in env and "C='new'" in env and "E='added'" in env and "F=" not in env


@needs_bash
def test_missing_host_packages_names_each_package_once(tmp_path):
    out = _source(tmp_path, 'HOST_TOOLS="bash:bash nosuch1:pkg-a nosuch2:pkg-a nosuch3:pkg-b"; missing_host_packages')
    assert out == "pkg-a pkg-b"


@needs_bash
def test_validators(tmp_path):
    out = _source(tmp_path, 'for m in 94:a6:7e:00:11:22 94:a6:7e:00:11 zz:a6:7e:00:11:22; do valid_mac "$m" && echo y || echo n; done; '
                            'for i in 192.168.1.1 192.168.1 x; do valid_ipv4 "$i" && echo y || echo n; done')
    assert out.split() == ["y", "n", "n", "y", "n", "n"]


# ---- the whole script, with fake system commands ----

FAKES = {
    "docker": r'''echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  "compose version") exit 0 ;;
  "compose config --services") printf 'proxy\ndashboard\n' ;;
  compose\ ps*) svc="${@: -1}"; if [ "$svc" = "${FAKE_DOWN:-}" ]; then echo restarting; else echo running; fi ;;
  compose\ exec\ -T\ dashboard*) printf '%s\n' ${FAKE_STORED:-} ;;
esac
exit 0''',
    "uname": 'echo "${FAKE_OS:-Linux}"',
    "id": 'echo 1000',
    "ip": r'''case "$*" in
  "route get 1.1.1.1") echo "1.1.1.1 via 192.168.1.1 dev enp1s0 src 192.168.1.200 uid 1000" ;;
  "route show default") echo "default via 192.168.1.1 dev enp1s0 proto dhcp src 192.168.1.200 metric 100" ;;
  "neigh show 192.168.1.1") echo "192.168.1.1 dev enp1s0 lladdr 94:a6:7e:00:11:22 REACHABLE" ;;
esac''',
    "ping": "exit 0",
    "timedatectl": "echo America/New_York",
    "systemctl": 'echo "systemctl $*" >> "$FAKE_LOG"; exit 0',
    "ufw": 'echo "ufw $*" >> "$FAKE_LOG"; exit 0',
    "curl": 'printf 401',
    "sleep": "exit 0",
}
for tool in ("ethtool", "conntrack", "nft", "tc", "python3", "systemd-sysusers", "firewall-cmd"):
    FAKES.setdefault(tool, "exit 1" if tool == "firewall-cmd" else "exit 0")


def _run_setup(tmp_path, answers: str = "", env: str | None = None, **extra):
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(REPO / "setup.sh", work / "setup.sh")
    if env is not None:
        (work / ".env").write_text(env, encoding="utf-8")
    fake = tmp_path / "bin"
    fake.mkdir()
    for name, body in FAKES.items():
        path = fake / name
        path.write_bytes(f"#!/usr/bin/env bash\n{body}\n".encode())
        path.chmod(0o755)
    log = tmp_path / "log"
    log.write_text("")
    ufw_conf = tmp_path / "ufw.conf"
    ufw_conf.write_text(f"ENABLED={extra.pop('UFW_ENABLED', 'yes')}\n")
    env_vars = {
        "FAKE_LOG": log.as_posix(), "OG_SETUP_VERIFY_TIMEOUT": "0", "OG_SETUP_SETTLE_SECONDS": "0",
        "OG_UFW_CONF": ufw_conf.as_posix(),
        **{k: str(v) for k, v in extra.items()},
    }
    exports = " ".join(f'{k}="{v}"' for k, v in env_vars.items())
    # cygpath: Git Bash on Windows needs /c/... in PATH (the "C:" colon splits it).
    fake_dir = fake.as_posix()
    cmd = (f'fake="$(cygpath -u "{fake_dir}" 2>/dev/null || echo "{fake_dir}")"; '
           f'export PATH="$fake:$PATH" {exports}; bash "{(work / "setup.sh").as_posix()}"')
    # Bytes, so Windows doesn't turn the answers' newlines into CRLF.
    raw = subprocess.run(["bash", "-c", cmd], input=answers.encode(), capture_output=True)
    result = subprocess.CompletedProcess(raw.args, raw.returncode, raw.stdout.decode(), raw.stderr.decode())
    env_text = (work / ".env").read_text() if (work / ".env").exists() else ""
    return result, env_text, log.read_text()


# LAN CIDR, time zone, user, password, LAN dashboard, block page, its IP,
# then interface, router IP, router MAC: defaults except the password and
# "allow the dashboard on the LAN".
FRESH_ANSWERS = "\n\n\npw$ #1\ny\n\n\n\n\n\n"


@needs_bash
def test_fresh_install_writes_every_setting_and_reports_its_checks(tmp_path):
    result, env, log = _run_setup(tmp_path, FRESH_ANSWERS)
    assert result.returncode == 0, result.stdout + result.stderr
    for line in ("LOCAL_NETWORK='192.168.1.0/24'", "HOUSEHOLD_TIME_ZONE='America/New_York'",
                 "DASHBOARD_PASSWORD='pw$ #1'", "DASHBOARD_BIND='0.0.0.0'",
                 "DASHBOARD_URL='http://192.168.1.200:8787'", "ARP_WORKER_IFACE='enp1s0'",
                 "GATEWAY_IP='192.168.1.1'", "GATEWAY_MAC='94:a6:7e:00:11:22'"):
        assert line in env
    assert re.search(r"^ADGUARD_PASSWORD='.{8,}'$", env, re.M)
    out = result.stdout
    assert "All present." in out
    assert "Skipped -- needs root" in out
    assert "ufw allow from 192.168.1.0/24 to any port 80,443,3129,3130,3131,5354,8787 proto tcp comment 'OptiGate'" in out
    assert "ok    containers running: proxy dashboard" in out
    assert "ok    dashboard answers at https://127.0.0.1:8787/ (HTTP 401)" in out
    assert "=== Done -- all checks passed ===" in out
    assert "docker compose --profile interception up -d" in out and "still blank" not in out
    assert "docker compose up -d --build" in log
    assert "ufw allow" not in log  # never applied without root and a yes


@needs_bash
def test_rerun_fills_missing_interception_settings_without_touching_others(tmp_path):
    env = "LOCAL_NETWORK='10.0.0.0/24'\nDASHBOARD_PASSWORD='keep me'\nADGUARD_PASSWORD='set'\nGATEWAY_IP=''\n"
    result, env_after, _ = _run_setup(tmp_path, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_PASSWORD='keep me'" in env_after and "ADGUARD_PASSWORD='set'" in env_after
    assert "GATEWAY_IP='192.168.1.1'" in env_after and "ARP_WORKER_IFACE='enp1s0'" in env_after
    assert "GATEWAY_MAC='94:a6:7e:00:11:22'" in env_after
    assert "Filled in missing .env settings" in result.stdout
    assert "ufw allow from 10.0.0.0/24 to any port 80,443,3129,3130,3131,5354 proto tcp" in result.stdout


# ---- first-run passwords leave .env once the dashboard has them (internal #176) ----

@needs_bash
def test_first_run_passwords_are_removed_once_the_dashboard_has_stored_them(tmp_path):
    result, env, log = _run_setup(tmp_path, FRESH_ANSWERS, FAKE_STORED="admin adguard")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_PASSWORD=''" in env and "ADGUARD_PASSWORD=''" in env
    assert "pw$ #1" not in env
    assert "FIRST_RUN_PASSWORDS_REMOVED='yes'" in env
    assert "ok    removed from .env: DASHBOARD_PASSWORD ADGUARD_PASSWORD" in result.stdout
    # The containers are started again without the values in their environment.
    assert log.count("docker compose up -d") == 2
    assert "=== Done -- all checks passed ===" in result.stdout


@needs_bash
def test_a_rerun_after_removal_does_not_generate_an_adguard_password_again(tmp_path):
    env = "DASHBOARD_PASSWORD=''\nADGUARD_PASSWORD=''\nFIRST_RUN_PASSWORDS_REMOVED='yes'\n"
    result, env_after, log = _run_setup(tmp_path, env=env, FAKE_STORED="admin adguard")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ADGUARD_PASSWORD=''" in env_after and "Generated a random ADGUARD_PASSWORD" not in result.stdout
    assert "Removing the first-run passwords" not in result.stdout
    assert log.count("docker compose up -d") == 1


@needs_bash
def test_a_password_stays_until_the_dashboard_confirms_it(tmp_path):
    env = "DASHBOARD_PASSWORD='keep me'\nADGUARD_PASSWORD='set'\n"
    result, env_after, log = _run_setup(tmp_path, env=env, FAKE_STORED="admin")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_PASSWORD=''" in env_after and "ADGUARD_PASSWORD='set'" in env_after
    assert "kept  ADGUARD_PASSWORD" in result.stdout
    # Nothing confirmed: nothing removed, no restart.
    second = tmp_path / "second"
    second.mkdir()
    result, env_after, log = _run_setup(second, env=env)
    assert "DASHBOARD_PASSWORD='keep me'" in env_after and "ADGUARD_PASSWORD='set'" in env_after
    assert "Run ./setup.sh again in a minute" in result.stdout
    assert log.count("docker compose up -d") == 1


@needs_bash
def test_passwords_stay_when_a_check_failed(tmp_path):
    env = "DASHBOARD_PASSWORD='keep me'\nADGUARD_PASSWORD='set'\n"
    result, env_after, _ = _run_setup(tmp_path, env=env, FAKE_DOWN="dashboard", FAKE_STORED="admin adguard")
    assert result.returncode == 1
    assert "DASHBOARD_PASSWORD='keep me'" in env_after and "ADGUARD_PASSWORD='set'" in env_after


@needs_bash
def test_a_container_that_is_not_running_fails_the_run(tmp_path):
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_DOWN="dashboard")
    assert result.returncode == 1
    assert "FAIL  not running: dashboard(restarting)" in result.stdout
    assert "Setup finished, but 1 check(s) failed" in result.stdout


@needs_bash
def test_non_linux_says_what_it_skipped(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_OS="Darwin")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "This isn't Linux (Darwin), so the host pieces were skipped" in result.stdout
    assert "Checking the host firewall" not in result.stdout
    assert "systemctl" not in log


@needs_bash
def test_setup_is_valid_bash():
    assert subprocess.run(["bash", "-n", str(REPO / "setup.sh")]).returncode == 0


@needs_bash
def test_a_disabled_ufw_gets_no_rules(tmp_path):
    """Ubuntu runs the ufw service even with the firewall disabled (the
    production box, 2026-09-29): only ufw.conf's ENABLED=yes counts."""
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\nLOCAL_NETWORK='10.0.0.0/24'\n", UFW_ENABLED="no")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "No active UFW or firewalld found" in result.stdout
    assert "ufw allow" not in result.stdout
