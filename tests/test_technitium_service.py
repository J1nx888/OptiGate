"""technitium/ and the technitium service in docker-compose.yml: a hardened
base service on the host network, Technitium's API kept on loopback, its
secrets made by the entrypoint and never put in .env or compose (internal #192),
the first-start setup in technitium/entrypoint.sh, and common/dns_layout.py
(docs/server/technitium.md). Text and YAML checks, plus the entrypoint's
secret functions run for real; the container itself is verified on the
smoke-test VM."""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

import dns_layout

REPO = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICE = COMPOSE["services"]["technitium"]
ENTRYPOINT_PATH = REPO / "technitium" / "entrypoint.sh"
LIB_DIR = REPO / "technitium" / "lib"
LIB_PATHS = sorted(LIB_DIR.glob("*.sh"))
MAIN = ENTRYPOINT_PATH.read_text(encoding="utf-8")
# The entrypoint and the functions it sources, as one text.
ENTRYPOINT = "\n".join([MAIN, *(path.read_text(encoding="utf-8") for path in LIB_PATHS)])
CODE = "\n".join(line for line in ENTRYPOINT.splitlines() if not line.lstrip().startswith("#"))
SECRET_NAMES = re.compile(r"TECHNITIUM_ADMIN_PASSWORD|TECHNITIUM_API_TOKEN|DNS_SERVER_AUTH_STATIC_SESSIONS|DNS_SERVER_ADMIN_PASSWORD")

needs_sh = pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")


def _function(name: str) -> str:
    """One shell function of the entrypoint, from its name to its closing brace."""
    start = ENTRYPOINT.index(f"{name}() {{")
    return ENTRYPOINT[start:ENTRYPOINT.index("\n}\n", start)]


def test_technitium_is_a_hardened_base_service_on_the_host_network():
    assert SERVICE["build"] == {"context": ".", "dockerfile": "technitium/Dockerfile"}
    assert SERVICE["container_name"] == "optigate-technitium"
    assert SERVICE["restart"] == "unless-stopped"
    assert "profiles" not in SERVICE
    assert SERVICE["network_mode"] == "host"
    assert SERVICE["cap_drop"] == ["ALL"]
    assert SERVICE["cap_add"] == ["CHOWN", "DAC_OVERRIDE", "FOWNER", "NET_BIND_SERVICE"]
    assert SERVICE["security_opt"] == ["no-new-privileges:true"]


def test_technitium_mounts_only_its_own_volumes():
    """internal #82: Technitium parses DNS from every LAN device, so it never
    mounts optigate_config (the database and the CA key) or optigate_secrets
    (the key to the stored secrets). The versions volume holds Technitium
    builds and the switch state, nothing else."""
    assert SERVICE["volumes"] == [
        "optigate_technitium:/etc/dns",
        f"optigate_dns:{dns_layout.DEFAULT_DIR}",
        f"optigate_technitium_auth:{Path(dns_layout.DEFAULT_API_TOKEN_FILE).parent.as_posix()}",
        "optigate_technitium_versions:/opt/technitium/versions",
    ]
    assert {"optigate_technitium", "optigate_dns", "optigate_technitium_auth",
            "optigate_technitium_versions"} <= set(COMPOSE["volumes"])


@pytest.mark.parametrize("number, accepted", [(0, False), (1, True), (65535, True), (65536, False)])
def test_is_port(number, accepted):
    assert dns_layout.is_port(number) is accepted


def test_nothing_starts_only_if_technitium_does():
    """A Technitium that won't start must not hold up any other service,
    and rebuilding one must not recreate it."""
    for name, service in COMPOSE["services"].items():
        assert "technitium" not in service.get("depends_on", []), name


DNS_PORT_VALUE = "${DNS_PORT:-5356}"
AWAY_COMPOSE = REPO / "phase3" / "tunnel-manager" / "compose.yml"


def test_every_dns_redirect_goes_to_the_port_technitium_listens_on():
    """A hand edit of one side alone would black-hole every intercepted device's DNS."""
    assert f"DNS_PORT={DNS_PORT_VALUE}" in SERVICE["environment"]
    assert f"-dns-redirect-port={DNS_PORT_VALUE}" in COMPOSE["services"]["nftables-manager"]["command"]


@pytest.mark.skipif(not AWAY_COMPOSE.exists(), reason="the away service isn't in this checkout")
def test_away_devices_dns_goes_to_the_port_technitium_listens_on():
    away = yaml.safe_load(AWAY_COMPOSE.read_text(encoding="utf-8"))

    assert f"-dns-port={DNS_PORT_VALUE}" in away["services"]["tunnel-manager"]["command"]


def test_only_technitium_writes_the_token_volume_and_only_the_controller_and_dashboard_read_it():
    """internal #192: Technitium writes the token; the controller and the
    dashboard read it read-only; the proxy, which runs Squid's helpers,
    never mounts it."""
    mounts = {
        name: [str(v) for v in service.get("volumes", []) if str(v).startswith("optigate_technitium_auth:")]
        for name, service in COMPOSE["services"].items()
    }
    assert {name: found for name, found in mounts.items() if found} == {
        "technitium": ["optigate_technitium_auth:/auth"],
        "controller": ["optigate_technitium_auth:/auth:ro"],
        "dashboard": ["optigate_technitium_auth:/auth:ro"],
    }


def test_first_start_environment_keeps_the_api_on_loopback_and_forwards_to_quad9():
    assert set(SERVICE["environment"]) == {
        "DNS_SERVER_DOMAIN=optigate-dns",
        "DNS_SERVER_WEB_SERVICE_LOCAL_ADDRESSES=127.0.0.1",
        "DNS_SERVER_WEB_SERVICE_HTTP_PORT=${TECHNITIUM_API_PORT:-5380}",
        "DNS_SERVER_RECURSION=AllowOnlyForPrivateNetworks",
        "DNS_SERVER_ENABLE_BLOCKING=false",
        "DNS_SERVER_ALLOW_TXT_BLOCKING_REPORT=false",
        "DNS_SERVER_FORWARDERS=https://dns10.quad9.net/dns-query (9.9.9.10)",
        "DNS_SERVER_FORWARDER_PROTOCOL=Https",
        "DNS_SERVER_STATS_MAX_STAT_FILE_DAYS=30",
        "DNS_PORT=${DNS_PORT:-5356}",
        "TECHNITIUM_API_PORT=${TECHNITIUM_API_PORT:-5380}",
    }


def test_no_technitium_secret_is_in_compose_env_example_or_setup():
    """internal #192: .env holds no secret after the first run (internal #176), and
    Technitium's token is needed at every start, so it lives on its own
    volume instead. Nothing configures either secret from outside."""
    compose_text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    for line in compose_text.splitlines():
        if not line.lstrip().startswith("#"):
            assert not SECRET_NAMES.search(line), line.strip()
    assert not SECRET_NAMES.search((REPO / ".env.example").read_text(encoding="utf-8"))
    assert not SECRET_NAMES.search((REPO / "setup.sh").read_text(encoding="utf-8"))


def test_healthcheck_waits_a_minute_before_judging_the_plugin_probe():
    """tests/test_technitium_pins.py checks what the probe must answer."""
    check = SERVICE["healthcheck"]
    assert check["test"][0] == "CMD-SHELL"
    assert "optigate-probe.home.arpa" in check["test"][1]
    assert check["start_period"] == "60s"


def test_the_image_is_pinned_by_tag_and_digest():
    dockerfile = (REPO / "technitium" / "Dockerfile").read_text(encoding="utf-8")
    assert re.findall(r"^FROM\s+(\S+)", dockerfile, re.M) == [
        "technitium/dns-server:15.6.0@sha256:1045db38fd2f2e4d9578f9168b7eb4862575469ed0ffc79e03f36bdc772a93b5",
        "mcr.microsoft.com/dotnet/sdk:10.0@sha256:e70cdb7f80b0348f5cb85f19a8f670fca061f033d57eed12fa003d58b0e06317",
        "technitium",
    ]
    assert 'ENTRYPOINT ["/entrypoint.sh"]' in dockerfile


def test_the_image_has_the_log_folder_technitiums_clean_up_timer_lists():
    """Logs go to the console, but the log manager's retention timer lists log.config's folder (the image's
    default) about a minute after each start and logs DirectoryNotFoundException when it is missing."""
    dockerfile = (REPO / "technitium" / "Dockerfile").read_text(encoding="utf-8")
    runtime = dockerfile.split("FROM technitium\n", 1)[1]

    assert "RUN mkdir -p /var/log/technitium/dns\n" in runtime

@needs_sh
def test_entrypoint_is_valid_sh():
    for path in (ENTRYPOINT_PATH, *LIB_PATHS):
        result = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
        assert result.returncode == 0, (path.name, result.stderr)


def test_the_entrypoint_sources_every_part_and_the_image_carries_them():
    loop = re.search(r"^for part in ([a-z ]+); do$", MAIN, re.M)
    assert loop is not None
    assert sorted(loop.group(1).split()) == sorted(path.stem for path in LIB_PATHS)
    dockerfile = (REPO / "technitium" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY technitium/lib /opt/optigate/entrypoint-lib\n" in dockerfile
    assert "\nLIB_DIR=/opt/optigate/entrypoint-lib\n" in MAIN


def test_entrypoint_bootstraps_without_stop_if_bind_fails_then_runs_with_it():
    """The first-start run listens on Technitium's default 0.0.0.0:53, which
    systemd-resolved may hold; the real run must stop on a bind failure
    instead of moving the API to 0.0.0.0."""
    assert '"$DOTNET" "$APP" "$CONFIG" &' in _function("bootstrap")
    assert MAIN.rstrip().endswith("run_with_watchdog")
    assert '"$DOTNET" "$APP" "$CONFIG" --stop-if-bind-fails &' in _function("run_with_watchdog")
    assert CODE.count("--stop-if-bind-fails") == 1


def test_entrypoint_writes_the_marker_only_after_stopping_the_bootstrap_server():
    body = _function("bootstrap")
    assert body.count('> "$MARKER"') == 1
    # "|| fail" picks the real stop, not the INT/TERM trap set before the start.
    assert body.index("api_call /api/user/logout") < body.index("stop_bootstrap_server || fail")
    assert body.index("stop_bootstrap_server || fail") < body.index('> "$MARKER"')
    assert 'if [ ! -f "$MARKER" ]; then' in CODE


def test_entrypoint_applies_the_settings_no_environment_variable_covers():
    body = _function("bootstrap")
    assert "api_call /api/settings/set" in body
    for setting in (
        '"dnsServerLocalEndPoints=0.0.0.0:$DNS_PORT,%s:%d"' % dns_layout.BOX_RESOLVER,
        '"dnsAppsEnableAutomaticUpdate=false"',
        '"dnsServerEnableCheckForUpdate=false"',
        '"logQueries=false"',
        '"saveCache=true"',
        '"cacheMaximumEntries=100000"',
        '"eDnsClientSubnet=false"',
    ):
        assert setting in body, setting
    assert "*'\"status\":\"ok\"'*" in _function("api_call")


def test_entrypoint_never_prints_a_secret_or_puts_one_on_a_command_line():
    """The admin password and the session token reach curl on stdin (any
    user on the host can read a process's command line), and no line that
    expands a secret writes to the log."""
    secret = re.compile(r"\$\{?#?(ADMIN_PASSWORD|API_TOKEN|SESSION_TOKEN)\b")
    assert "set -x" not in ENTRYPOINT
    for line in ENTRYPOINT.splitlines():
        if secret.search(line):
            assert not re.search(r"\becho\b|\blog\b|>&2", line), line.strip()
            assert "curl" not in line.split("|", 1)[0], line.strip()
    assert '--data-urlencode "pass@-"' in _function("login")
    assert "-H @-" in _function("api_call")


def test_secrets_reach_only_the_technitium_process_that_needs_them():
    """The password goes only to the bootstrap start's environment; the
    static session only to the real start's command line, never exported (so
    it isn't in `docker inspect`, nor in the watchdog's or dig's environment)."""
    assert 'DNS_SERVER_ADMIN_PASSWORD="$ADMIN_PASSWORD" "$DOTNET" "$APP" "$CONFIG" &' in _function("bootstrap")
    assert ('DNS_SERVER_AUTH_STATIC_SESSIONS="admin:$API_TOKEN" "$DOTNET" "$APP" "$CONFIG" --stop-if-bind-fails &'
            in _function("run_with_watchdog"))
    assert CODE.count("DNS_SERVER_AUTH_STATIC_SESSIONS") == 1
    assert not re.search(r"^\s*export\b", CODE, re.M)
    assert CODE.count("DNS_SERVER_ADMIN_PASSWORD") == 1


def test_every_start_makes_sure_the_token_exists_before_anything_starts():
    """A deleted token file is how the token is rotated, so the check runs
    at every start, not only the first."""
    main = CODE[CODE.index("\ncheck_ports\n"):]
    assert main.index("ensure_api_token") < main.index('if [ ! -f "$MARKER" ]; then')
    assert "ensure_admin_password" in _function("bootstrap")
    assert "write_secret \"$TOKEN_FILE\" 0440 root:13" in _function("ensure_api_token")
    assert "write_secret \"$PASSWORD_FILE\" 0400 root:root" in _function("ensure_admin_password")


def test_the_secret_umask_does_not_reach_technitium():
    """Technitium inherits this script's umask, and the dashboard must read
    the files the plugin writes on /config/dns."""
    body = _function("write_secret")
    assert "( umask 077 && printf '%s' \"$4\" > \"$tmp\" )" in body
    umasks = [line for line in CODE.splitlines() if "umask" in line]
    assert all("( umask 077 && " in line for line in umasks), "each in a subshell of its own"


def test_entrypoint_prepares_the_dns_volume_with_the_contracts_modes():
    """/config/dns and sets/ 0755 root:root; events/ and counts/ 2775
    root:13 (the dashboard's gid). Without CAP_FSETID a setgid bit only
    sticks while the group is root's, so they get their mode before their
    group."""
    assert f"DNS_DIR={dns_layout.DEFAULT_DIR}\n" in ENTRYPOINT
    body = _function("prepare_dns_dir")
    assert (f'mkdir -p "$DNS_DIR/{dns_layout.SETS_DIR}" "$DNS_DIR/{dns_layout.EVENTS_DIR}" '
            f'"$DNS_DIR/{dns_layout.COUNTS_DIR}"') in body
    assert 'chmod 0755 "$DNS_DIR" "$DNS_DIR/sets"' in body
    assert body.index('chmod 2775 "$DNS_DIR/events" "$DNS_DIR/counts"') < body.index(
        'chown root:13 "$DNS_DIR/events" "$DNS_DIR/counts"')
    assert "\nprepare_dns_dir\n" in CODE


def test_dns_layout_holds_the_shared_contract_values():
    assert (dns_layout.DEFAULT_DIR, dns_layout.POLICY_FILE, dns_layout.STATUS_FILE) == (
        "/config/dns", "policy.json", "status.json")
    assert (dns_layout.SETS_DIR, dns_layout.EVENTS_DIR, dns_layout.PENDING_EVENTS_FILE) == (
        "sets", "events", "pending.jsonl")
    assert dns_layout.COUNTS_DIR == "counts"
    assert dns_layout.PROBE_NAME == "optigate-probe.home.arpa"
    assert dns_layout.BOX_RESOLVER == ("127.0.0.153", 53)
    assert dns_layout.DEFAULT_API_PORT == 5380
    assert dns_layout.STATUS_MAX_AGE_SECONDS == 30
    assert dns_layout.DEFAULT_API_TOKEN_FILE == "/auth/api-token"
    assert f'AUTH_DIR={Path(dns_layout.DEFAULT_API_TOKEN_FILE).parent.as_posix()}\n' in ENTRYPOINT
    assert 'TOKEN_FILE="$AUTH_DIR/api-token"\n' in ENTRYPOINT


# ---- the secret functions, run for real ----

def _functions_only() -> str:
    """The entrypoint without its main block: every definition, nothing run."""
    return MAIN[:MAIN.index('\n[ "${OG_ENTRYPOINT_LIB:-}" = 1 ] && return 0\n')]


def _run(tmp_path: Path, script: str, chown_fails: bool = False) -> subprocess.CompletedProcess:
    """Runs SCRIPT after the entrypoint's definitions, with its paths moved
    into tmp_path and chown stubbed out (the test isn't root). /auth is left
    for the entrypoint to create, as on a container without that mount."""
    shim = tmp_path / "bin"
    shim.mkdir(exist_ok=True)
    (shim / "chown").write_text(f"#!/bin/sh\nexit {1 if chown_fails else 0}\n", encoding="utf-8")
    (shim / "chown").chmod(0o755)
    (tmp_path / "etc").mkdir(exist_ok=True)
    prelude = _functions_only().replace("AUTH_DIR=/auth", f"AUTH_DIR='{(tmp_path / 'auth').as_posix()}'")
    prelude = prelude.replace("CONFIG=/etc/dns", f"CONFIG='{(tmp_path / 'etc').as_posix()}'")
    env = dict(os.environ, PATH=f"{shim.as_posix()}{os.pathsep}{os.environ['PATH']}",
               OG_ENTRYPOINT_LIB="1", OG_ENTRYPOINT_LIB_DIR=LIB_DIR.as_posix())
    # A file, not `sh -c`: Git for Windows' sh cuts a -c script at about 8 KB.
    run_script = tmp_path / "run.sh"
    run_script.write_text(prelude + "\n" + script + "\n", encoding="utf-8", newline="\n")
    return subprocess.run(["sh", run_script.as_posix()], capture_output=True, text=True, env=env)


@needs_sh
def test_the_token_is_made_once_kept_and_remade_when_missing_or_damaged(tmp_path):
    token_file = tmp_path / "auth" / "api-token"
    first = _run(tmp_path, "ensure_api_token")
    assert first.returncode == 0, first.stderr
    token = token_file.read_text(encoding="utf-8")
    assert re.fullmatch(r"[0-9a-f]{64}", token)
    assert "making a new API token" in first.stderr
    assert token not in first.stdout + first.stderr

    again = _run(tmp_path, "ensure_api_token")
    assert again.returncode == 0 and token_file.read_text(encoding="utf-8") == token
    assert again.stderr == ""

    token_file.chmod(0o644)  # Windows can't unlink a read-only file; Linux can
    token_file.unlink()  # how the token is rotated
    rotated = _run(tmp_path, "ensure_api_token")
    assert rotated.returncode == 0
    assert re.fullmatch(r"[0-9a-f]{64}", token_file.read_text(encoding="utf-8"))
    assert token_file.read_text(encoding="utf-8") != token

    token_file.chmod(0o644)
    token_file.write_text("NOT-A-TOKEN", encoding="utf-8")
    repaired = _run(tmp_path, "ensure_api_token")
    assert repaired.returncode == 0
    assert "damaged" in repaired.stderr
    assert re.fullmatch(r"[0-9a-f]{64}", token_file.read_text(encoding="utf-8"))
    assert not list((tmp_path / "auth").glob("*.tmp.*"))


@needs_sh
def test_the_admin_password_is_made_once_and_kept(tmp_path):
    password_file = tmp_path / "etc" / "optigate-admin-password"
    first = _run(tmp_path, 'ensure_admin_password; printf %s "${#ADMIN_PASSWORD}"')
    assert first.returncode == 0, first.stderr
    password = password_file.read_text(encoding="utf-8")
    assert re.fullmatch(r"[A-Za-z0-9+/]{24}", password)
    assert first.stdout == "24"
    assert password not in first.stdout + first.stderr

    again = _run(tmp_path, "ensure_admin_password")
    assert again.returncode == 0 and password_file.read_text(encoding="utf-8") == password


@needs_sh
@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_the_secret_files_get_their_modes(tmp_path):
    result = _run(tmp_path, "umask 022; ensure_api_token; ensure_admin_password; umask")
    assert result.returncode == 0, result.stderr
    assert stat.S_IMODE((tmp_path / "auth" / "api-token").stat().st_mode) == 0o440
    assert stat.S_IMODE((tmp_path / "etc" / "optigate-admin-password").stat().st_mode) == 0o400
    assert stat.S_IMODE((tmp_path / "auth").stat().st_mode) == 0o750
    # The shell's own umask is untouched by write_secret's subshell.
    assert result.stdout.strip() == "0022"


@needs_sh
def test_a_failed_write_leaves_no_copy_of_the_secret(tmp_path):
    """A write that fails part-way (here chown) removes its temporary file and
    stops the start; leftovers from an earlier crash are removed at the next."""
    (tmp_path / "auth").mkdir()
    (tmp_path / "auth" / "api-token.tmp.999").write_text("0" * 64, encoding="utf-8")
    failed = _run(tmp_path, 'if write_secret "$TOKEN_FILE" 0440 root:13 secret-value; then echo status=0; else echo status=1; fi', chown_fails=True)
    assert "status=1" in failed.stdout
    assert not (tmp_path / "auth" / "api-token").exists()
    assert sorted(f.name for f in (tmp_path / "auth").iterdir()) == ["api-token.tmp.999"]
    cleaned = _run(tmp_path, "ensure_api_token")
    assert cleaned.returncode == 0, cleaned.stderr
    assert sorted(f.name for f in (tmp_path / "auth").iterdir()) == ["api-token"]


@needs_sh
def test_a_damaged_password_is_replaced_only_before_technitium_has_an_admin(tmp_path):
    password_file = tmp_path / "etc" / "optigate-admin-password"
    (tmp_path / "etc").mkdir()
    password_file.write_text("short", encoding="utf-8")
    replaced = _run(tmp_path, "ensure_admin_password")
    assert replaced.returncode == 0, replaced.stderr
    assert re.fullmatch(r"[A-Za-z0-9+/]{24}", password_file.read_text(encoding="utf-8"))

    password_file.chmod(0o644)
    password_file.write_text("short", encoding="utf-8")
    (tmp_path / "etc" / "auth.config").write_text("", encoding="utf-8")
    refused = _run(tmp_path, "ensure_admin_password")
    assert refused.returncode == 1
    assert "remove the optigate_technitium volume" in refused.stderr
    assert password_file.read_text(encoding="utf-8") == "short"


# ---- the watchdog, run for real against a stand-in server ----

_STAND_IN_SERVER = "sh -c ': > \"$READY\"; exec sleep 30'"


def _watch(tmp_path: Path, dig: str, server: str = _STAND_IN_SERVER, kill_seconds: int = 30) -> tuple[subprocess.CompletedProcess, Path]:
    """Runs watch_plugin beside a stand-in server, as run_with_watchdog does
    (the server a child of this shell, the watchdog in the background), with
    dig replaced by DIG and every sleep shortened to 0.1 s. SERVER creates
    the file $READY once it is set up (e.g. its TERM trap installed); the
    watchdog starts only then, or its first stop could come too early."""
    flag = tmp_path / "watchdog-stopped"
    ready = tmp_path / "server-ready"
    script = f"""
WATCHDOG_FLAG='{flag.as_posix()}'
WATCHDOG_KILL_SECONDS={kill_seconds}
READY='{ready.as_posix()}'
export READY
sleep() {{ command sleep 0.1; }}
dig() {{ {dig}; }}
{server} &
server=$!
# A watchdog that never stops the server would hang the test: end it here.
( command sleep 20 </dev/null >/dev/null 2>&1; echo "test timeout" >&2; kill -KILL "$server" 2>/dev/null ) &
guard=$!
waited=0
until [ -f "$READY" ] || [ "$waited" -ge 200 ]; do command sleep 0.05; waited=$((waited + 1)); done
watch_plugin "$server" &
watchdog=$!
status=0
wait "$server" || status=$?
kill "$watchdog" "$guard" 2>/dev/null || true
echo "server exit $status"
"""
    return _run(tmp_path, script), flag


@needs_sh
def test_the_watchdog_stops_a_server_that_answers_without_the_plugin(tmp_path):
    """Technitium's first answer decides: any DNS answer that isn't the
    plugin's TXT means the plugin didn't load, so the server is stopped at
    once rather than serving devices unfiltered."""
    result, flag = _watch(tmp_path, "echo ';; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 1'")
    assert "server exit 143" in result.stdout, result.stdout + result.stderr
    assert "stopping Technitium so devices get no DNS rather than unfiltered DNS" in result.stderr
    assert "killing it" not in result.stderr
    assert "test timeout" not in result.stderr
    assert flag.exists()


@needs_sh
def test_the_watchdog_stops_the_server_after_three_missed_probes(tmp_path):
    counter = (tmp_path / "probes").as_posix()
    dig = (f"c=$(cat '{counter}' 2>/dev/null || echo 0); echo $((c + 1)) > '{counter}'; "
           "if [ \"$c\" -eq 0 ]; then echo '\"policy=none\"'; fi")
    result, flag = _watch(tmp_path, dig)
    assert "server exit 143" in result.stdout, result.stdout + result.stderr
    assert "probe got no answer (1 of 3)" in result.stderr
    assert "probe got no answer (3 of 3)" in result.stderr
    assert "probe got no answer (4 of 3)" not in result.stderr
    assert "isn't answering" in result.stderr
    assert flag.exists()


@needs_sh
def test_the_watchdog_kills_a_server_that_ignores_term(tmp_path):
    """A shutdown that hangs would otherwise keep answering devices without
    the plugin."""
    result, flag = _watch(
        tmp_path, "echo ';; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 1'",
        server="sh -c 'trap \"\" TERM; : > \"$READY\"; while :; do sleep 1; done'", kill_seconds=1)
    assert "server exit 137" in result.stdout, result.stdout + result.stderr
    assert "didn't stop within 1 s; killing it" in result.stderr
    assert "test timeout" not in result.stderr
    assert flag.exists()
