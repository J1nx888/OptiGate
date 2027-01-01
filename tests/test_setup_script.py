"""setup.sh (internal #136): a fresh install is fully set up by the script, and it
stays that way -- every host-level piece in the repo is installed by it, every
compose variable is documented, the firewall ports match what interception
redirects to, and a run checks its own end state.

The functional tests run setup.sh from a temporary copy with fake `docker`,
`ip`, `uname`, `id`, `systemctl`, `ufw`, `curl`... first on PATH, so nothing
on this machine is touched."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
SETUP = (REPO / "setup.sh").read_text(encoding="utf-8")
EXECUTABLE_MODE = "100755"

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def test_setup_is_executable_in_git():
    """The docs run `sudo ./setup.sh`; git keeps the mode, a Windows checkout doesn't."""
    entry = subprocess.run(["git", "ls-files", "-s", "setup.sh"], cwd=REPO, capture_output=True, text=True,
                           check=True).stdout
    assert entry.split()[0] == EXECUTABLE_MODE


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
        watch = unit.with_suffix(".path")
        if unit.suffix == ".service" and watch.is_file():
            # Started only by its .path watch (internal #749): the upgrade service runs
            # setup.sh itself, so restarting it here would end the upgrade.
            assert re.search(rf"install -m 644 {re.escape(watch.relative_to(REPO).as_posix())} ", SETUP)
            assert re.search(rf"systemctl enable {re.escape(watch.name)} &&\s+systemctl restart {re.escape(watch.name)}",
                             SETUP)
            assert f"systemctl restart {unit.name}" not in SETUP and f"--now {unit.name}" not in SETUP
        elif unit.suffix == ".service":
            assert f"systemctl enable --now {unit.name}" in SETUP, f"setup.sh doesn't enable {unit.name}"
            # `enable --now` leaves a running unit on its old script; a re-run
            # (an upgrade) restarts it so the new copy runs.
            assert re.search(rf"systemctl enable {re.escape(unit.name)} &&\s+systemctl restart {re.escape(unit.name)}",
                             SETUP), \
                f"setup.sh doesn't restart {unit.name}"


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
OPTIONAL_BLANK = {"SAFETY_CHECKER"}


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
    go_ports = (REPO / "phase3" / "gocommon" / "ports" / "ports.go").read_text(encoding="utf-8")
    named = dict(re.findall(r"^\s*(\w+)\s*=\s*(\d+)$", go_ports, re.MULTILINE))
    targets = [name for name in named if re.search(rf"redirect to :%d\".*ports\.{name}\)", adapter)]
    redirected = {named[name] for name in targets}
    dashboard = (REPO / "dashboard" / "dashboard.py").read_text(encoding="utf-8")
    served = set(re.findall(r'host="0\.0\.0\.0", port=(\d+)', dashboard))
    assert {"3129", "3130", "3131"} <= redirected and {"80", "3131"} <= served
    ports = _lan_ports(tmp_path, "DASHBOARD_BIND='0.0.0.0'\n")
    # The DNS redirects go to Technitium's DNS_PORT: the compose default.
    assert redirected | served | {"5356", "8787"} <= set(ports["tcp"])
    assert "5354" not in ports["tcp"]
    assert ports["udp"] == ["5356"]


@needs_bash
def test_firewall_ports_follow_env(tmp_path):
    # An older install's ADGUARD_DNS_PORT is ignored: nothing listens on it now.
    env = "DASHBOARD_BIND='127.0.0.1'\nADGUARD_DNS_PORT='5399'\nDNS_PORT='5398'\n"
    ports = _lan_ports(tmp_path, env)
    assert "8787" not in ports["tcp"] and "5398" in ports["tcp"] and "5399" not in ports["tcp"]
    assert ports["udp"] == ["5398"]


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
def test_env_value_reads_comments_and_line_endings_the_way_compose_does(tmp_path):
    """`DNS_PORT=5356 # x` went into the ufw rule as "5356 # x" (#463)."""
    (tmp_path / ".env").write_bytes(
        b"PORT=5356 # where devices' DNS goes\r\nQ='pw #1' # kept\r\nH=a#b\nBLANK=''\r\nSP=x   \n")
    out = _source(tmp_path, 'for k in PORT Q H BLANK SP; do printf "[%s]" "$(env_value $k)"; done')
    assert out == "[5356][pw #1][a#b][][x]"


@needs_bash
def test_cidr_list_validator(tmp_path):
    out = _source(tmp_path, 'for v in "192.168.1.0/24" "192.168.1.0/24 10.0.0.5" "192.168.1.0/24," '
                            '"192.168.1.0/33" "" "lan"; do valid_cidr_list "$v" && echo y || echo n; done')
    assert out.split() == ["y", "y", "n", "n", "n", "n"]


@needs_bash
def test_missing_host_packages_names_each_package_once(tmp_path):
    out = _source(tmp_path, 'HOST_TOOLS="bash:bash nosuch1:pkg-a nosuch2:pkg-a nosuch3:pkg-b"; missing_host_packages')
    assert out == "pkg-a pkg-b"


@needs_bash
@pytest.mark.parametrize("reported, state", [
    ("enabled", "enabled"), ("disabled", "disabled"), ("masked", "masked"),
    ("masked-runtime", "masked"), ("not-found", "absent"), ("", "absent"),
])
def test_power_profiles_state(tmp_path, reported, state):
    fake = f'systemctl() {{ [ -n "{reported}" ] && echo "{reported}"; return 1; }}; '
    assert _source(tmp_path, fake + "power_profiles_state") == state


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
  info) [ -z "${FAKE_NO_DAEMON:-}" ] || exit 1 ;;
  "ps -aq --filter name=^optigate-") [ -z "${FAKE_EXISTING:-}" ] || echo 0123abcd ;;
  "ps -aq --filter name=^optigate-adguard$") [ -z "${FAKE_OLD_DNS:-}" ] || echo 4567efab ;;
  inspect*config_files*optigate-dashboard) [ -z "${FAKE_OVERLAY:-}" ] || echo "$PWD/docker-compose.yml,$PWD/$FAKE_OVERLAY" ;;
  inspect*config_files*) ;;
  inspect*compose.project*optigate-dashboard) [ -z "${FAKE_RUNNING:-}" ] || echo optigate ;;
  ps\ --filter\ label=com.docker.compose.project=*) printf '%s\n' ${FAKE_RUNNING:-} ;;
  inspect\ *optigate-controller) [ -z "${FAKE_INTERCEPTION:-}" ] || echo "$FAKE_INTERCEPTION" ;;
  inspect\ *optigate-safety-worker)
    if grep -q '^docker compose.* up -d --build safety-worker$' "$FAKE_LOG"; then echo "${FAKE_CHECKER_AFTER:-running}"
    elif [ -n "${FAKE_CHECKER:-}" ]; then echo "$FAKE_CHECKER"; fi ;;
  "info -f {{.DockerRootDir}}") echo /var/lib/docker ;;
  inspect\ *optigate-tunnel-manager) [ -z "${FAKE_TUNNEL:-}" ] || echo "$FAKE_TUNNEL" ;;
  compose*\ ps\ -aq\ *) printf '%s\n' ${FAKE_THERE:-} ;;
  "ps -q --filter name=^optigate-") printf '%s\n' ${FAKE_BEFORE:-} ;;
  "ps --filter name=^optigate- --format {{.Names}}")
    if grep -q '^docker start' "$FAKE_LOG"; then printf '%s\n' ${FAKE_NAMES_AFTER:-}; else printf '%s\n' ${FAKE_NAMES:-}; fi ;;
  start\ *) exit 0 ;;
  compose*--profile\ interception\ --profile\ away\ config\ --services) printf '%s\n' ${FAKE_NAMED_KNOWN:-} ;;
  compose*--profile\ \*\ config\ --services)
    [ -n "${FAKE_OLD_COMPOSE:-}" ] && exit 1
    printf '%s\n' ${FAKE_KNOWN:-proxy dashboard controller extra-service} ;;
  "compose config --services") printf 'proxy\ndashboard\n' ;;
  "compose --profile interception config --services") printf 'proxy\ndashboard\ncontroller\n' ;;
  compose*\ ps\ -a\ *)
    svc="${@: -1}"; if [ "$svc" = "${FAKE_DOWN:-}" ]; then echo restarting; else echo running; fi ;;
  "compose exec -T dashboard cat /models/shipped.json") [ -z "${FAKE_MODELS_CURRENT:-}" ] || cat safety-models/shipped.json ;;
  compose\ exec\ -T\ dashboard*) printf '%s\n' ${FAKE_STORED:-} ;;
  compose*\ build\ *) [ -z "${FAKE_BUILD_FAILS:-}" ] || exit 1 ;;
  compose*\ up\ -d*)
    [ ! -f .setup-unfinished ] || sed 's/^/unfinished /' .setup-unfinished >> "$FAKE_LOG"
    [ -z "${FAKE_UP_FAILS:-}" ] || exit 1
    [ -z "${FAKE_UP_FAILS_ONCE:-}" ] || [ -f up-tried ] || { touch up-tried; exit 1; } ;;
esac
exit 0''',
    "uname": 'echo "${FAKE_OS:-Linux}"',
    "id": 'echo "${FAKE_UID:-1000}"',
    "ip": r'''case "$*" in
  "route get 1.1.1.1") echo "1.1.1.1 via 192.168.1.1 dev enp1s0 src 192.168.1.200 uid 1000" ;;
  "route show default") echo "default via 192.168.1.1 dev enp1s0 proto dhcp src 192.168.1.200 metric 100" ;;
  "neigh show 192.168.1.1") echo "192.168.1.1 dev enp1s0 lladdr 94:a6:7e:00:11:22 REACHABLE" ;;
esac''',
    "ping": "exit 0",
    "nproc": 'echo "${FAKE_CORES:-8}"',
    "df": r'''echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/sda1 999999999 1 $(( ${FAKE_FREE_GB:-200} * 1024 * 1024 )) 1% /"''',
    "timedatectl": "echo America/New_York",
    # FAKE_PPD: what `is-enabled` reports for power-profiles-daemon (nothing: not installed).
    "systemctl": r'''echo "systemctl $*" >> "$FAKE_LOG"
[ "$*" = "is-enabled power-profiles-daemon.service" ] && [ -n "${FAKE_PPD:-}" ] && echo "$FAKE_PPD"
[ "$*" != "${FAKE_SYSTEMCTL_FAILS:-}" ]''',
    # As root, the host steps install into /etc and /usr/local: logged only.
    "install": 'echo "install $*" >> "$FAKE_LOG"',
    "modprobe": "exit 0",
    "sysctl": "exit 0",
    "ufw": 'echo "ufw $*" >> "$FAKE_LOG"; exit 0',
    "curl": 'printf 401',
    # FAKE_SS: "tcp 0.0.0.0:80"-style lines; printed under ss's header line.
    "ss": r'''proto=tcp; [ "$1" = -lun ] && proto=udp
echo "State Recv-Q Send-Q Local-Address:Port Peer-Address:Port"
printf '%s\n' "${FAKE_SS:-}" | while read -r p addr; do
  [ "$p" = "$proto" ] && echo "LISTEN 0 4096 $addr 0.0.0.0:*"
done
exit 0''',
    "sleep": "exit 0",
    # FAKE_FETCH_FAILS: fetch.py can't download (no network, or no release).
    "python3": r'''echo "python3 $*" >> "$FAKE_LOG"
case "$*" in *fetch.py*) [ -z "${FAKE_FETCH_FAILS:-}" ] || exit 1 ;; esac
exit 0''',
}
FAKES["flock"] = '[ -z "${FAKE_LOCK_HELD:-}" ]'
for tool in ("ethtool", "conntrack", "nft", "tc", "systemd-sysusers", "firewall-cmd"):
    FAKES.setdefault(tool, "exit 1" if tool == "firewall-cmd" else "exit 0")


UNFINISHED = ".setup-unfinished"


def _run_setup(tmp_path, answers: str = "", env: str | None = None, files: tuple[str, ...] = (),
               shipped: bool = False, unfinished: str | None = None, **extra):
    work = tmp_path / "work"
    work.mkdir()
    if unfinished is not None:
        (work / UNFINISHED).write_bytes(unfinished.encode())
    shutil.copy(REPO / "setup.sh", work / "setup.sh")
    if shipped:
        (work / "safety-models").mkdir()
        shutil.copy(REPO / "safety-models" / "shipped.json", work / "safety-models" / "shipped.json")
    for name in files:
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text("services: {}\n", encoding="utf-8")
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
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_bytes(f"processor\t: 0\nflags\t\t: {extra.pop('CPU_FLAGS', 'fpu fma f16c avx avx2')}\n".encode())
    meminfo = tmp_path / "meminfo"
    meminfo.write_bytes(f"MemTotal:       {extra.pop('MEMORY_GB', 15) * 1024 * 1024} kB\n".encode())
    env_vars = {
        "FAKE_LOG": log.as_posix(), "OG_SETUP_VERIFY_TIMEOUT": "0", "OG_SETUP_SETTLE_SECONDS": "0",
        "OG_UFW_CONF": ufw_conf.as_posix(),
        "OG_CPUINFO_PATH": cpuinfo.as_posix(),
        "OG_MEMINFO_PATH": meminfo.as_posix(),
        "OG_IP_FORWARD_PATH": (tmp_path / "ip_forward").as_posix(),
        "OG_SETUP_LOCK": (tmp_path / "setup.lock").as_posix(),
        "OG_SYSTEMD_RUN_DIR": tmp_path.as_posix(),
        "OG_UPGRADE_DEFAULTS": (tmp_path / "optigate-upgrade").as_posix(),
        "OG_SETUP_TTY": (tmp_path / "tty").as_posix(),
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


# LAN CIDR, time zone, user, password, LAN dashboard, this machine's IP,
# then interface, router IP, router MAC: defaults except the password and
# "allow the dashboard on the LAN".
FRESH_ANSWERS = "\n\n\npw$ #1\ny\n\n\n\n\n"


@needs_bash
def test_fresh_install_writes_every_setting_and_reports_its_checks(tmp_path):
    result, env, log = _run_setup(tmp_path, FRESH_ANSWERS)
    assert result.returncode == 0, result.stdout + result.stderr
    for line in ("LOCAL_NETWORK='192.168.1.0/24'", "HOUSEHOLD_TIME_ZONE='America/New_York'",
                 "DASHBOARD_PASSWORD='pw$ #1'", "DASHBOARD_BIND='0.0.0.0'",
                 "DASHBOARD_URL='http://192.168.1.200:8787'", "ARP_WORKER_IFACE='enp1s0'",
                 "GATEWAY_IP='192.168.1.1'", "GATEWAY_MAC='94:a6:7e:00:11:22'"):
        assert line in env
    assert "ADGUARD" not in env
    out = result.stdout
    assert "All present." in out
    assert "Skipped -- needs root" in out
    assert "ufw allow from 192.168.1.0/24 to any port 80,443,3129,3130,3131,5356,8787 proto tcp comment 'OptiGate'" in out
    assert "ufw allow from 192.168.1.0/24 to any port 5356 proto udp comment 'OptiGate DNS'" in out
    assert "ok    containers running: dashboard proxy" in out
    assert "ok    dashboard answers at https://127.0.0.1:8787/ (HTTP 401)" in out
    assert "=== Done -- all checks passed ===" in out
    assert "docker compose --profile interception up -d" in out and "still blank" not in out
    assert "docker compose up -d --build" in log
    assert "--profile interception" not in log  # never started by setup
    assert "ufw allow" not in log  # never applied without root and a yes
    assert "http://192.168.1.200/ca-cert" in out  # port 80: reachable while 8787 is local-only
    assert "WARNING: something on this machine already listens" not in out


@needs_bash
@pytest.mark.parametrize("ppd, expected", [
    ("", "Not installed -- nothing to do."),
    ("masked", "Already masked."),
    ("enabled", "  sudo systemctl mask --now power-profiles-daemon.service"),
])
def test_power_profiles_daemon_is_named_with_the_command_to_mask_it(tmp_path, ppd, expected):
    """It put the CPU policy back to balanced after every reboot (2026-11-05)."""
    result, _env, log = _run_setup(tmp_path, FRESH_ANSWERS, FAKE_PPD=ppd)
    assert result.returncode == 0, result.stdout + result.stderr
    assert expected in result.stdout
    assert "systemctl mask" not in log  # never without root and a yes


@needs_bash
def test_rerun_fills_missing_interception_settings_without_touching_others(tmp_path):
    env = "LOCAL_NETWORK='10.0.0.0/24'\nDASHBOARD_PASSWORD='keep me'\nGATEWAY_IP=''\n"
    result, env_after, _ = _run_setup(tmp_path, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_PASSWORD='keep me'" in env_after
    assert "GATEWAY_IP='192.168.1.1'" in env_after and "ARP_WORKER_IFACE='enp1s0'" in env_after
    assert "GATEWAY_MAC='94:a6:7e:00:11:22'" in env_after
    assert "Filled in missing .env settings" in result.stdout
    assert "ufw allow from 10.0.0.0/24 to any port 80,443,3129,3130,3131,5356 proto tcp" in result.stdout


@needs_bash
def test_a_missing_box_address_is_filled_in_and_a_set_one_is_kept(tmp_path):
    """Without DASHBOARD_URL the certificate download, the block page and
    https://optigate.home are off (2026-12-03 install review)."""
    result, env_after, _ = _run_setup(tmp_path, env="DASHBOARD_URL=''\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_URL='http://192.168.1.200:8787'" in env_after
    kept = tmp_path / "kept"
    kept.mkdir()
    _result, env_kept, _ = _run_setup(kept, env="DASHBOARD_URL='http://10.0.0.5:8787'\n")
    assert "DASHBOARD_URL='http://10.0.0.5:8787'" in env_kept and "192.168.1.200" not in env_kept


@needs_bash
def test_a_typed_box_address_that_is_not_ipv4_is_asked_again(tmp_path):
    answers = "\n\n\npw\ny\noptigate.local\n10.0.0.5\n\n\n\n"
    result, env, _ = _run_setup(tmp_path, answers)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "'optigate.local' isn't an IPv4 address" in result.stdout
    assert "DASHBOARD_URL='http://10.0.0.5:8787'" in env


@needs_bash
def test_a_lan_range_that_is_not_a_cidr_is_asked_again(tmp_path):
    answers = "192.168.1.0/24, 10.0.0.0/8\n192.168.1.0/24 10.0.0.0/8\n\n\npw\ny\n\n\n\n\n"
    result, env, _ = _run_setup(tmp_path, answers)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "isn't a CIDR like 192.168.1.0/24" in result.stdout
    assert "LOCAL_NETWORK='192.168.1.0/24 10.0.0.0/8'" in env


@needs_bash
def test_the_printed_interception_commands_work_from_anywhere(tmp_path):
    """install.sh leaves .env root-only in /opt/optigate; the printed
    commands ran from the wrong folder without sudo (2026-12-03)."""
    result, _, _ = _run_setup(tmp_path, FRESH_ANSWERS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "&& sudo docker compose --profile interception up -d" in result.stdout
    assert "sudo docker compose stop controller arp-worker nftables-manager technitium-builder" in result.stdout


# ---- first-run passwords leave .env once the dashboard has them (internal #176) ----

@needs_bash
def test_first_run_passwords_are_removed_once_the_dashboard_has_stored_them(tmp_path):
    result, env, log = _run_setup(tmp_path, FRESH_ANSWERS, FAKE_STORED="admin")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_PASSWORD=''" in env
    assert "pw$ #1" not in env
    assert "ok    removed from .env: DASHBOARD_PASSWORD" in result.stdout
    # The containers are started again without the values in their environment,
    # naming the same services one by one (internal #729: a restart named them all as one).
    assert log.count("docker compose up -d") == 2
    assert "docker compose up -d dashboard proxy\n" in log
    assert "=== Done -- all checks passed ===" in result.stdout


@needs_bash
def test_a_leftover_adguard_password_is_blanked_without_a_restart(tmp_path):
    """Nothing reads it since AdGuard was removed and no container is given it, so it goes
    whatever the dashboard holds."""
    env = "DASHBOARD_PASSWORD=''\nADGUARD_USERNAME='admin'\nADGUARD_PASSWORD='old'\n"
    result, env_after, log = _run_setup(tmp_path, env=env, FAKE_STORED="")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ADGUARD_PASSWORD=''" in env_after and "'old'" not in env_after
    assert "ok    removed from .env: ADGUARD_PASSWORD" in result.stdout
    assert "Run ./setup.sh again" not in result.stdout
    assert log.count("docker compose up -d") == 1


@needs_bash
def test_a_rerun_with_no_passwords_left_changes_nothing(tmp_path):
    env = "DASHBOARD_PASSWORD=''\nADGUARD_PASSWORD=''\n"
    result, env_after, log = _run_setup(tmp_path, env=env, FAKE_STORED="admin")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ADGUARD_PASSWORD=''" in env_after
    assert "Removing the first-run passwords" not in result.stdout
    assert log.count("docker compose up -d") == 1


@needs_bash
def test_a_password_stays_until_the_dashboard_confirms_it(tmp_path):
    env = "DASHBOARD_PASSWORD='keep me'\n"
    result, env_after, log = _run_setup(tmp_path, env=env, FAKE_STORED="admin")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DASHBOARD_PASSWORD=''" in env_after
    # Nothing confirmed: nothing removed, no restart.
    second = tmp_path / "second"
    second.mkdir()
    result, env_after, log = _run_setup(second, env=env)
    assert "DASHBOARD_PASSWORD='keep me'" in env_after
    assert "kept  DASHBOARD_PASSWORD" in result.stdout
    assert "Run ./setup.sh again in a minute" in result.stdout
    assert log.count("docker compose up -d") == 1


@needs_bash
def test_passwords_stay_when_a_check_failed(tmp_path):
    env = "DASHBOARD_PASSWORD='keep me'\n"
    result, env_after, _ = _run_setup(tmp_path, env=env, FAKE_DOWN="dashboard", FAKE_STORED="admin")
    assert result.returncode == 1
    assert "DASHBOARD_PASSWORD='keep me'" in env_after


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


# ---- deploying onto a real machine: daemon, ports, upgrades ----

@needs_bash
def test_an_unreachable_docker_daemon_stops_before_anything_changes(tmp_path):
    result, env, log = _run_setup(tmp_path, FRESH_ANSWERS, FAKE_NO_DAEMON=1)
    assert result.returncode == 1
    assert "can't reach the Docker daemon" in result.stdout
    assert env == "" and "compose up" not in log


@needs_bash
def test_a_first_install_names_ports_something_else_already_holds(tmp_path):
    busy = "tcp 0.0.0.0:80\ntcp [::]:80\ntcp 127.0.0.1:3000\ntcp 0.0.0.0:22\nudp 0.0.0.0:5356"
    result, _, _ = _run_setup(tmp_path, FRESH_ANSWERS, FAKE_SS=busy)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already listens on ports OptiGate needs:\n  tcp/80(dashboard) udp/5356(technitium)\n" in result.stdout


@needs_bash
def test_ports_held_by_optigate_itself_are_not_reported(tmp_path):
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_SS="tcp 0.0.0.0:80", FAKE_EXISTING=1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already listens on ports" not in result.stdout


@needs_bash
def test_an_upgrade_from_1_0_removes_its_dns_container_after_the_new_ones_start(tmp_path):
    """internal #729: 1.0.x ran its DNS server as optigate-adguard. Nothing reads it now, so it
    goes after the new containers are up; its volumes (and AdGuardHome.yaml) stay."""
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_OLD_DNS="1",
                                FAKE_INTERCEPTION="running")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker rm -f optigate-adguard" in log
    assert log.index("--profile interception up -d --build") < log.index("docker rm -f optigate-adguard")
    assert "volume" not in log
    assert "ok    AdGuard Home's container removed" in result.stdout


@needs_bash
def test_without_the_1_0_dns_container_nothing_is_removed(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker rm" not in log
    assert "AdGuard Home's container" not in result.stdout


@needs_bash
def test_a_running_interception_layer_is_rebuilt_with_the_rest(tmp_path):
    """Its images copy common/*.py: left alone, an upgrade leaves the
    controller on the old code."""
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="running")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker compose --profile interception up -d --build" in log
    assert "ok    containers running: controller dashboard proxy" in result.stdout


@needs_bash
def test_a_running_interception_layer_starts_a_service_this_version_adds_to_it(tmp_path):
    """internal #729: a 1.0.x box never ran technitium-builder; naming only the running services left it uncreated."""
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="running",
                                FAKE_RUNNING="dashboard")
    assert result.returncode == 0, result.stdout + result.stderr
    [up] = [line for line in log.splitlines() if " up -d --build" in line]
    assert up.split(" up -d --build ")[1].split() == ["controller", "dashboard", "proxy"]


@needs_bash
def test_a_stopped_interception_layer_gets_new_images_and_stays_stopped(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="exited")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker compose --profile interception build controller arp-worker nftables-manager technitium-builder" in log
    assert "--profile interception up" not in log
    assert "ok    containers running: dashboard proxy\n" in result.stdout


@needs_bash
def test_an_upgrade_keeps_the_compose_files_and_services_the_box_runs_with(tmp_path):
    """internal #463: the upgrade ran with the default file alone, so a box started with an overlay lost the
    overlay's mounts and its service kept the old image."""
    overlay = "extra/compose.yml"
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", files=("docker-compose.yml", overlay),
                                FAKE_OVERLAY=overlay, FAKE_RUNNING="dashboard extra-service")
    assert result.returncode == 0, result.stdout + result.stderr
    [up] = [line for line in log.splitlines() if " up -d --build" in line]
    assert re.search(r"docker compose -f \S+/docker-compose\.yml -f \S+/extra/compose\.yml up -d --build ", up), up
    assert up.split(" up -d --build ")[1].split() == ["dashboard", "extra-service"]


@needs_bash
def test_an_upgrade_leaves_out_a_running_service_this_version_no_longer_has(tmp_path):
    """internal #729: a 1.0.x box still runs its old DNS server; naming it made Compose refuse the whole upgrade."""
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_RUNNING="dashboard retired-dns",
                                FAKE_KNOWN="proxy dashboard controller")
    assert result.returncode == 0, result.stdout + result.stderr
    [up] = [line for line in log.splitlines() if " up -d --build" in line]
    assert up.split(" up -d --build ")[1].split() == ["dashboard", "proxy"]


@needs_bash
def test_a_compose_too_old_for_every_profile_keeps_every_running_service(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_RUNNING="dashboard extra-service",
                                FAKE_OLD_COMPOSE="1")
    assert result.returncode == 0, result.stdout + result.stderr
    [up] = [line for line in log.splitlines() if " up -d --build" in line]
    assert up.split(" up -d --build ")[1].split() == ["dashboard", "extra-service", "proxy"]


@needs_bash
def test_a_compose_file_outside_this_folder_is_not_used(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_OVERLAY="../elsewhere.yml")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker compose up -d --build dashboard proxy\n" in log


@needs_bash
def test_ip_forwarding_off_is_named_before_interception_is_tried(tmp_path):
    (tmp_path / "ip_forward").write_text("0\n")
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "It also needs IP forwarding, which is off on this machine" in result.stdout
    second = tmp_path / "on"
    second.mkdir()
    (second / "ip_forward").write_text("1\n")
    result, _, _ = _run_setup(second, env="ADGUARD_PASSWORD='x'\n")
    assert "IP forwarding" not in result.stdout


# ---- safety scanning's box models (internal #730) ----

def _release() -> str:
    return json.loads((REPO / "safety-models" / "shipped.json").read_text(encoding="utf-8"))["release"]


@needs_bash
def test_a_new_box_downloads_and_installs_the_safety_models(tmp_path):
    result, _, log = _run_setup(tmp_path, FRESH_ANSWERS, shipped=True)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = [line for line in log.splitlines() if line.startswith("python3 ")]
    assert len(calls) == 2
    assert "safety-models/fetch.py --where box --out " in calls[0]
    folder = calls[0].split("--out ")[1]
    assert calls[1] == f"python3 -I safety-models/install_box.py --from {folder}"
    assert f"ok    safety scanning models: {_release()} installed" in result.stdout
    assert "=== Done -- all checks passed ===" in result.stdout


@needs_bash
def test_a_box_whose_models_are_current_downloads_nothing(tmp_path):
    result, _, log = _run_setup(tmp_path, FRESH_ANSWERS, shipped=True, FAKE_MODELS_CURRENT="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not [line for line in log.splitlines() if line.startswith("python3 ")]
    assert f"ok    safety scanning models: {_release()} installed" in result.stdout


@needs_bash
def test_a_failed_model_download_warns_without_failing_setup_or_installing(tmp_path):
    result, _, log = _run_setup(tmp_path, FRESH_ANSWERS, shipped=True, FAKE_FETCH_FAILS="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "install_box.py" not in log
    assert "warn  couldn't install safety scanning's box models" in result.stdout
    assert "=== Done -- all checks passed ===" in result.stdout


@needs_bash
def test_the_safety_models_step_can_be_skipped(tmp_path):
    result, _, log = _run_setup(tmp_path, FRESH_ANSWERS, shipped=True, OG_SKIP_SAFETY_MODELS="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not [line for line in log.splitlines() if line.startswith("python3 ")]
    assert "safety scanning models" not in result.stdout


# ---- the pre-2.0 setup.sh review ----

needs_posix_owners = pytest.mark.skipif(not hasattr(__import__("os"), "geteuid"), reason="needs POSIX owners")


@needs_bash
def test_env_fill_starts_a_new_line_after_a_last_line_without_one(tmp_path):
    (tmp_path / ".env").write_bytes(b"A='x'")
    _source(tmp_path, "env_fill B y")
    assert (tmp_path / ".env").read_text().splitlines() == ["A='x'", "B='y'"]


@needs_bash
@needs_posix_owners
def test_a_checkout_another_account_can_change_is_named(tmp_path):
    """Root runs setup.sh and .git/config from it: whoever can edit them has root."""
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("")
    (tmp_path / ".git" / "config").chmod(0o666)
    out = _source(tmp_path, "checkout_unsafe_paths")
    assert f"{tmp_path.as_posix()}/.git/config" in out.splitlines()


def test_old_bash_is_refused_before_anything_runs():
    """macOS's bash 3.2 has no mapfile, and an empty array is unset under set -u."""
    check = SETUP.index("BASH_VERSINFO[0]")
    assert check < SETUP.index('cd "$(dirname "$0")"') and "needs bash 4.4" in SETUP


@needs_bash
def test_a_compose_without_every_profile_still_leaves_out_a_retired_service(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_RUNNING="dashboard retired-dns",
                                FAKE_OLD_COMPOSE="1", FAKE_NAMED_KNOWN="proxy dashboard controller tunnel-manager")
    assert result.returncode == 0, result.stdout + result.stderr
    [up] = [line for line in log.splitlines() if " up -d --build" in line]
    assert up.split(" up -d --build ")[1].split() == ["dashboard", "proxy"]


@needs_bash
def test_the_firewall_rules_name_the_away_from_home_tunnel(tmp_path):
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\nLOCAL_NETWORK='10.0.0.0/24'\nTUNNEL_PORT='51999'\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ufw allow 51999/udp comment 'OptiGate away from home'" in result.stdout
    assert "ufw route allow in on optigate0" in result.stdout


@needs_bash
def test_a_stopped_tunnel_gets_its_new_image_and_stays_stopped(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_TUNNEL="exited")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker compose --profile away build tunnel-manager" in log
    assert "--profile away up" not in log


CHECKER_ASKED = "Its checker on this machine looks for bullying"
CHECKER_UP = "docker compose --profile safety up -d --build safety-worker"
SET_UP = "ADGUARD_PASSWORD='x'\n"


@needs_bash
@pytest.mark.parametrize("answer, kept, installed", [("y\n", "yes", True), ("\n", "no", False)], ids=["yes", "no"])
def test_the_safety_checker_is_asked_about_once_and_starts_after_the_rest(tmp_path, answer, kept, installed):
    result, env, log = _run_setup(tmp_path, answer, env=SET_UP)
    assert result.returncode == 0, result.stdout + result.stderr
    assert CHECKER_ASKED in result.stdout
    assert f"SAFETY_CHECKER='{kept}'" in env
    assert (CHECKER_UP in log) is installed
    if installed:
        assert log.index("docker compose up -d --build") < log.index(CHECKER_UP)
        assert "ok    safety scanning's checker running" in result.stdout


@needs_bash
@pytest.mark.parametrize("kept, installed", [("yes", True), ("Yes", True), ("no", False)])
def test_an_answered_safety_checker_is_not_asked_about_again(tmp_path, kept, installed):
    result, _, log = _run_setup(tmp_path, env=f"{SET_UP}SAFETY_CHECKER={kept}\n")
    assert CHECKER_ASKED not in result.stdout
    assert (CHECKER_UP in log) is installed


@needs_bash
def test_without_an_answer_the_safety_checker_is_left_out_and_asked_about_next_time(tmp_path):
    result, env, log = _run_setup(tmp_path, env=SET_UP)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Setup asks again next time." in result.stdout
    assert "SAFETY_CHECKER" not in env and CHECKER_UP not in log


@needs_bash
@pytest.mark.parametrize("machine, needs", [
    ({"FAKE_CORES": "2"}, "at least 4 processor cores"),
    ({"CPU_FLAGS": "fpu avx"}, "an x86-64 processor with AVX2"),
    ({"MEMORY_GB": 8}, "16 GB of memory"),
    ({"FAKE_FREE_GB": "12"}, "30 GB of free disk space"),
], ids=["cores", "cpu", "memory", "disk"])
def test_a_machine_that_cannot_take_the_safety_checker_is_not_asked(tmp_path, machine, needs):
    result, env, log = _run_setup(tmp_path, "y\n", env=SET_UP, **machine)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"Safety scanning's checker is left out: it needs {needs}." in result.stdout
    assert "SAFETY_CHECKER" not in env and CHECKER_UP not in log


@needs_bash
def test_a_box_that_already_runs_the_safety_checker_keeps_it(tmp_path):
    """Even one short of disk: its images are already there."""
    result, env, log = _run_setup(tmp_path, env=SET_UP, FAKE_CHECKER="running", FAKE_RUNNING="dashboard safety-worker",
                                  FAKE_KNOWN="proxy dashboard safety-worker", FAKE_FREE_GB="12")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SAFETY_CHECKER='yes'" in env
    started = [line for line in log.splitlines() if " up -d" in line and "safety-worker" in line]
    assert started == [CHECKER_UP]


@needs_bash
def test_a_safety_checker_turned_off_is_removed(tmp_path):
    result, _, log = _run_setup(tmp_path, env=f"{SET_UP}SAFETY_CHECKER=no\n", FAKE_CHECKER="running")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "docker rm -f optigate-safety-worker" in log and CHECKER_UP not in log


@needs_bash
def test_an_unclear_setting_leaves_the_safety_checker_as_it_is(tmp_path):
    result, _, log = _run_setup(tmp_path, env=f"{SET_UP}SAFETY_CHECKER=true\n", FAKE_CHECKER="running")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "is 'true', neither yes nor no" in result.stdout
    assert "docker rm -f optigate-safety-worker" not in log and CHECKER_UP not in log


@needs_bash
@pytest.mark.parametrize("trouble, says", [
    ({"FAKE_CHECKER_AFTER": "restarting"}, "couldn't install, update or start safety scanning's checker"),
    ({"FAKE_CORES": "2"}, "isn't started: it needs at least 4 processor cores"),
], ids=["fails", "too few cores"])
def test_a_safety_checker_that_cannot_start_is_a_warning(tmp_path, trouble, says):
    result, _, _ = _run_setup(tmp_path, env=f"{SET_UP}SAFETY_CHECKER=yes\n", **trouble)
    assert result.returncode == 0, result.stdout + result.stderr
    assert says in result.stdout and "=== Done -- all checks passed ===" in result.stdout


def test_a_plain_start_leaves_the_safety_checker_out():
    """Docker refuses its two pinned cores on a small machine, which would fail the whole start."""
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    assert compose["services"]["safety-worker"]["profiles"] == ["safety"]


@needs_bash
def test_a_failed_build_of_a_stopped_layer_does_not_end_the_upgrade(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="exited",
                                FAKE_BUILD_FAILS="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "warn  couldn't build the interception layer's images" in result.stdout
    assert "=== Done -- all checks passed ===" in result.stdout


@needs_bash
def test_a_stopped_service_from_an_overlay_fails_the_check(tmp_path):
    overlay = "extra/compose.yml"
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", files=("docker-compose.yml", overlay),
                              FAKE_OVERLAY=overlay, FAKE_RUNNING="dashboard extra-service", FAKE_DOWN="extra-service")
    assert result.returncode == 1
    assert "FAIL  not running: extra-service(restarting)" in result.stdout


@needs_bash
def test_going_back_restarts_the_old_containers_when_the_start_fails(tmp_path):
    """The restore hook stops the box; a failed start must not leave it down."""
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_UP_FAILS="1",
                                FAKE_BEFORE="aaa bbb", OG_SETUP_BEFORE_UP="docker hook-ran")
    assert result.returncode == 1
    lines = log.splitlines()
    hook = lines.index("docker hook-ran")
    assert [line for line in lines[hook:] if " up -d " in line][1:] and "docker start aaa bbb" in lines[hook:]
    assert not [line for line in lines if "up -d --build" in line]


@needs_bash
@pytest.mark.parametrize("stops", ["FAKE_BUILD_FAILS", "hook"])
def test_going_back_leaves_the_box_running_when_it_stops_before_the_start(tmp_path, stops):
    """A run cut short had already stopped the box when this one began (internal #823)."""
    failing = {"FAKE_BUILD_FAILS": "1"} if stops == "FAKE_BUILD_FAILS" else {}
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_THERE="ccc ddd",
                                OG_SETUP_BEFORE_UP="exit 1" if stops == "hook" else "docker hook-ran", **failing)
    assert result.returncode == 1
    assert "docker start ccc ddd" in log and " up -d " not in log


@needs_bash
def test_a_failed_start_is_tried_again(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_UP_FAILS_ONCE="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert log.count("docker compose up -d --build dashboard proxy\n") == 2
    assert "docker start" not in log and not (tmp_path / "work" / UNFINISHED).exists()


@needs_bash
def test_a_start_that_keeps_failing_starts_the_containers_there_are(tmp_path):
    """The containers from before may be gone by then, replaced by ones that never started (internal #823)."""
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="running",
                                FAKE_UP_FAILS="1", FAKE_BEFORE="aaa", FAKE_THERE="ccc ddd",
                                FAKE_NAMES="optigate-dashboard optigate-controller", FAKE_NAMES_AFTER="optigate-dashboard")
    assert result.returncode == 1
    assert "docker start aaa ccc ddd" in log
    unfinished = (tmp_path / "work" / UNFINISHED).read_text()
    assert unfinished.splitlines() == ["interception=running", "files=", "service=controller", "service=dashboard",
                                       "service=proxy"]


@needs_bash
@pytest.mark.parametrize("unfinished, kept", [(None, False), ("interception=running\nfiles=\n", True)],
                         ids=["after a whole run", "after a run cut short"])
def test_a_failed_run_with_everything_back_leaves_no_note(tmp_path, unfinished, kept):
    """A later run would start a layer the parent stopped in between."""
    result, _, _ = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="running",
                              FAKE_UP_FAILS="1", FAKE_BEFORE="aaa bbb", unfinished=unfinished,
                              FAKE_NAMES="optigate-dashboard optigate-controller",
                              FAKE_NAMES_AFTER="optigate-controller optigate-new optigate-dashboard")
    assert result.returncode == 1
    assert (tmp_path / "work" / UNFINISHED).exists() is kept


@needs_bash
def test_a_run_after_one_cut_short_starts_what_ran_before_it(tmp_path):
    """The layer looked stopped on purpose, so filtering stayed off and the run reported success (internal #823)."""
    overlay = "extra/compose.yml"
    files = f"{tmp_path.as_posix()}/work/docker-compose.yml,{tmp_path.as_posix()}/work/{overlay}"
    if os.name == "nt":  # setup.sh compares them with Git Bash's own form of its folder.
        files = subprocess.run(["bash", "-c", f'cygpath -u {files.replace(",", " ")} | paste -sd,'],
                               capture_output=True, text=True, check=True).stdout.strip()
    result, _, log = _run_setup(
        tmp_path, env="ADGUARD_PASSWORD='x'\n", files=("docker-compose.yml", overlay), FAKE_INTERCEPTION="created",
        unfinished=f"interception=running\nfiles={files}\nservice=controller\nservice=extra-service\nservice=gone\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "this run starts it again" in result.stdout
    [up] = [line for line in log.splitlines() if " up -d --build" in line]
    assert re.search(r"-f \S+/extra/compose\.yml --profile interception up -d --build ", up), up
    assert up.split(" up -d --build ")[1].split() == ["controller", "extra-service"]
    assert "unfinished interception=running" in log
    assert not (tmp_path / "work" / UNFINISHED).exists()


@needs_bash
def test_a_layer_stopped_on_purpose_is_remembered_as_stopped(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_INTERCEPTION="exited",
                                unfinished="interception=stopped\nfiles=\nservice=dashboard\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "--profile interception up" not in log


@needs_bash
def test_the_version_is_recorded_before_the_model_download(tmp_path):
    record = SETUP.index("record-installed --checkout")
    assert record < SETUP.index("safety-models/fetch.py")
    assert 'timeout "$models_timeout"' in SETUP


@needs_bash
def test_a_held_setup_lock_stops_a_second_run_before_anything_changes(tmp_path):
    result, env, log = _run_setup(tmp_path, FRESH_ANSWERS, FAKE_LOCK_HELD="1")
    assert result.returncode == 1
    assert "still going" in result.stderr
    assert env == "" and " up -d" not in log and " build" not in log


@needs_bash
def test_a_redone_password_the_dashboard_never_used_is_named(tmp_path):
    result, env, _ = _run_setup(tmp_path, env="DASHBOARD_PASSWORD='new one'\n", FAKE_STORED="admin")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "isn't the one" in result.stdout and "in .env: that one is never used" in result.stdout
    assert "DASHBOARD_PASSWORD=''" in env


@needs_bash
def test_the_matching_password_is_removed_without_a_note(tmp_path):
    result, env, _ = _run_setup(tmp_path, env="DASHBOARD_PASSWORD='same'\n", FAKE_STORED="admin matches")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "isn't the one" not in result.stdout and "DASHBOARD_PASSWORD=''" in env


@needs_bash
def test_the_password_leaves_env_when_a_check_other_than_the_dashboard_failed(tmp_path):
    result, env, _ = _run_setup(tmp_path, env="DASHBOARD_PASSWORD='pw'\n", FAKE_DOWN="proxy",
                                FAKE_STORED="admin matches")
    assert result.returncode == 1
    assert "DASHBOARD_PASSWORD=''" in env


@needs_bash
def test_a_generated_password_goes_to_the_terminal_not_the_output(tmp_path):
    answers = "\n\n\n\ny\n\n\n\n\n"
    result, env, _ = _run_setup(tmp_path, answers)
    assert result.returncode == 0, result.stdout + result.stderr
    password = re.search(r"DASHBOARD_PASSWORD='([^']+)'", env).group(1)
    assert password not in result.stdout
    assert password in (tmp_path / "tty").read_text()


@needs_bash
def test_without_a_terminal_a_generated_password_is_kept_in_env_to_read(tmp_path):
    answers = "\n\n\n\ny\n\n\n\n\n"
    result, env, _ = _run_setup(tmp_path, answers, FAKE_STORED="admin matches",
                                OG_SETUP_TTY=(tmp_path / "none" / "tty").as_posix())
    assert result.returncode == 0, result.stdout + result.stderr
    password = re.search(r"DASHBOARD_PASSWORD='([^']+)'", env).group(1)
    assert password not in result.stdout
    assert "sudo grep DASHBOARD_PASSWORD" in result.stdout and "kept  DASHBOARD_PASSWORD" in result.stdout


@needs_bash
def test_a_failed_host_step_is_counted_and_the_containers_still_start(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_UID="0",
                                FAKE_SYSTEMCTL_FAILS="restart optigate-nic-tuning.service")
    assert result.returncode == 1
    assert "warn  couldn't install the NIC tuning" in result.stdout
    assert "systemctl restart optigate-ipv6-watch.service" in log
    assert "docker compose up -d --build" in log
    assert "FAIL  1 host step(s) didn't install" in result.stdout


@needs_bash
def test_without_systemd_the_units_are_skipped(tmp_path):
    result, _, log = _run_setup(tmp_path, env="ADGUARD_PASSWORD='x'\n", FAKE_UID="0",
                                OG_SYSTEMD_RUN_DIR=(tmp_path / "none").as_posix())
    assert "doesn't run systemd" in result.stdout
    assert "systemctl enable" not in log
    assert "docker compose up -d --build" in log
