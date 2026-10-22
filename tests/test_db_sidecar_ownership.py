"""Every container that opens /config/optigate.db must leave its -wal/-shm
files writable by uid 13 (`proxy`), the user the dashboard and Squid's
helpers run as. SQLite removes both files when the last connection closes
and the next opener recreates them: a uid-13 process owns them outright,
and a root process hands them to the database's owner with fchown(),
which needs CAP_CHOWN and whose failure SQLite ignores. A root opener
without it leaves them root-owned, and every uid-13 process then gets
"attempt to write a readonly database" (smoke-test VM, 2026-10-09: the
controller, after internal #83 dropped its capabilities).

Static checks on docker-compose.yml and the Dockerfiles; the live
behavior needs Docker."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((REPO / "docker-compose.yml").read_text())
DATABASE_VOLUME = "optigate_config"
DATABASE_OWNER = "proxy"


def _database_services() -> dict[str, dict]:
    return {
        name: service
        for name, service in COMPOSE["services"].items()
        if any(str(volume).startswith(f"{DATABASE_VOLUME}:") for volume in service.get("volumes", []))
    }


def _image_user(service: dict) -> str:
    build = service["build"]
    dockerfile = REPO / build["context"] / build.get("dockerfile", "Dockerfile")
    users = re.findall(r"^USER\s+(\S+)", dockerfile.read_text(), re.M)
    return users[-1] if users else "root"


def _keeps_chown(service: dict) -> bool:
    dropped = service.get("cap_drop", [])
    added = service.get("cap_add", [])
    if "ALL" in dropped:
        return "CHOWN" in added
    return "CHOWN" not in dropped


def test_the_database_volume_is_mounted_by_exactly_the_four_services_that_open_it():
    assert set(_database_services()) == {"proxy", "dashboard", "nftables-manager", "controller"}


def test_every_container_that_opens_the_database_runs_as_its_owner_or_as_root_with_chown():
    for name, service in _database_services().items():
        user = _image_user(service)
        if user == DATABASE_OWNER:
            continue

        assert user == "root", f"{name} runs as {user}, which can neither own nor hand over the WAL files"
        assert _keeps_chown(service), (
            f"{name} opens the database as root without CAP_CHOWN: the -wal/-shm files it "
            "creates stay root-owned and uid 13 can no longer write the database"
        )


def test_the_proxy_entrypoint_opens_the_database_as_the_proxy_user():
    entrypoint = (REPO / "proxy" / "entrypoint.sh").read_text()
    assert 'AS_PROXY="runuser -u proxy --"' in entrypoint
    python_runs = [line for line in entrypoint.splitlines() if re.search(r"\bpython3\b", line) and not line.lstrip().startswith("#")]
    assert python_runs
    assert all(line.startswith("$AS_PROXY python3") for line in python_runs)
