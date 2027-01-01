"""The image technitium/Dockerfile builds compiles the OptiGate DNS plugin
against the server's own Technitium DLLs; builds and tests outside it use the
same version's DLLs (dns-plugin/tools/fetch-technitium-refs.sh: Technitium's
release archive, or a source build at the release's commits). Both must be the
same version, or the plugin's SDK types stop being the host's
(docs/server/technitium.md, "Image build stages"). Also guards the image's
plugin stage, the install-before-start order, the watchdog, the probe
healthcheck and the build-context ignores."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
DOCKERFILE = (REPO / "technitium" / "Dockerfile").read_text(encoding="utf-8")
# The entrypoint, then the functions it sources.
ENTRYPOINT = "\n".join(
    path.read_text(encoding="utf-8")
    for path in [REPO / "technitium" / "entrypoint.sh", *sorted((REPO / "technitium" / "lib").glob("*.sh"))]
)
FETCH_REFS = (REPO / "dns-plugin" / "tools" / "fetch-technitium-refs.sh").read_text(encoding="utf-8")
VERSIONS_TEXT = (REPO / "technitium" / "versions.json").read_text(encoding="utf-8")
VERSIONS = json.loads(VERSIONS_TEXT)

_TECHNITIUM_PIN = re.compile(r"technitium/dns-server:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}")
_IMAGE_VERSION = re.compile(r"technitium/dns-server:(\d+\.\d+\.\d+)@sha256:")


def _functions_that_start_technitium(script: str) -> set[str]:
    names: set[str] = set()
    current = None
    for line in script.splitlines():
        definition = re.match(r"^([a-z_]+)\(\) \{", line)
        if definition:
            current = definition.group(1)
        elif line == "}":
            current = None
        elif current and '"$APP"' in line:
            names.add(current)
    return names


def test_the_reference_dlls_are_the_technitium_version_the_image_runs():
    # The checksum and the commits themselves are checked when the script runs.
    assert len(set(_TECHNITIUM_PIN.findall(DOCKERFILE))) == 1
    version = _IMAGE_VERSION.search(DOCKERFILE).group(1)
    assert re.search(rf"^VERSION={re.escape(version)}$", FETCH_REFS, re.M)
    assert 'ARCHIVE_URL="https://download.technitium.com/dns/archive/$VERSION/DnsServerPortable.tar.gz"' in FETCH_REFS
    assert re.search(r"^ARCHIVE_SHA256=[0-9a-f]{64}$", FETCH_REFS, re.M)
    assert re.search(r"^SERVER_COMMIT=[0-9a-f]{40}$", FETCH_REFS, re.M)
    assert re.search(r"^LIBRARY_COMMIT=[0-9a-f]{40}$", FETCH_REFS, re.M)
    assert '"v$VERSION"' in FETCH_REFS and '"dns-server-v$VERSION"' in FETCH_REFS
    assert not re.search(r"^\s*docker\s", FETCH_REFS, re.M), "the self-hosted CI runners have no Docker"


def test_the_plugin_is_built_in_a_digest_pinned_sdk_stage_against_the_image_dlls():
    assert re.search(r"^FROM mcr\.microsoft\.com/dotnet/sdk:10\.0@sha256:[0-9a-f]{64} AS plugin-build$", DOCKERFILE, re.M)
    assert "-p:TechnitiumRefs=/technitium-refs" in DOCKERFILE
    assert "COPY --from=plugin-build /out /opt/optigate/dns-app" in DOCKERFILE


def test_the_plugin_is_installed_before_technitium_ever_starts():
    starters = _functions_that_start_technitium(ENTRYPOINT)
    lines = ENTRYPOINT.splitlines()
    assert "run_with_watchdog" in starters
    assert "install_plugin" in lines
    before_install = [line.strip() for line in lines[: lines.index("install_plugin")]]
    for name in starters:
        assert name not in before_install, f"{name} starts Technitium before install_plugin"
    top_level = [line for line in lines if '"$APP"' in line and not line.startswith(("#", " ", "\t"))]
    assert top_level == [], "every Technitium start goes through a function"


def test_the_watchdog_stops_technitium_rather_than_serve_unfiltered_dns():
    assert "stopping Technitium so devices get no DNS rather than unfiltered DNS" in ENTRYPOINT
    assert 'TXT "$PROBE_NAME"' in ENTRYPOINT
    assert "run_with_watchdog" in ENTRYPOINT.splitlines()


def test_the_compose_healthcheck_requires_a_loaded_policy_version():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    check = " ".join(compose["services"]["technitium"]["healthcheck"]["test"])
    assert "optigate-probe.home.arpa" in check
    assert '"policy=[0-9a-f]{64}"' in check


def test_host_plugin_outputs_never_enter_the_image_build_context():
    ignored = {
        line.strip() for line in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert {"dns-plugin/**/bin", "dns-plugin/**/obj", "dns-plugin/refs"} <= ignored


def test_the_bundled_version_is_the_same_in_the_image_versions_json_and_the_fetch_script():
    version = _IMAGE_VERSION.search(DOCKERFILE).group(1)
    assert re.search(rf"^ENV TECHNITIUM_BUNDLED_VERSION={re.escape(version)}$", DOCKERFILE, re.M)
    assert VERSIONS["bundled"] == version
    release = next(item for item in VERSIONS["releases"] if item["version"] == version)
    assert release["archive_sha256"] == re.search(r"^ARCHIVE_SHA256=([0-9a-f]{64})$", FETCH_REFS, re.M).group(1)
    assert release["server_commit"] == re.search(r"^SERVER_COMMIT=([0-9a-f]{40})$", FETCH_REFS, re.M).group(1)
    assert release["library_commit"] == re.search(r"^LIBRARY_COMMIT=([0-9a-f]{40})$", FETCH_REFS, re.M).group(1)


def test_versions_json_lists_each_known_release_on_one_line_from_the_floor_up():
    """technitium/builder/build-version.sh reads the file with grep and sed."""
    assert VERSIONS["floor"] == "15.6.0", "the owner's floor"
    assert re.search(r'^  "floor": "\d+\.\d+\.\d+",$', VERSIONS_TEXT, re.M)
    floor = tuple(int(part) for part in VERSIONS["floor"].split("."))
    lines = VERSIONS_TEXT.splitlines()
    for release in VERSIONS["releases"]:
        assert tuple(int(part) for part in release["version"].split(".")) >= floor
        assert re.fullmatch(r"[0-9a-f]{64}", release["archive_sha256"])
        assert re.fullmatch(r"[0-9a-f]{40}", release["server_commit"])
        assert re.fullmatch(r"[0-9a-f]{40}", release["library_commit"])
        line = (f'    {{"version": "{release["version"]}", "archive_sha256": "{release["archive_sha256"]}", '
                f'"server_commit": "{release["server_commit"]}", "library_commit": "{release["library_commit"]}"}}')
        assert line in lines or line + "," in lines, release["version"]
    assert b"\r" not in (REPO / "technitium" / "versions.json").read_bytes(), "LF only (.gitattributes)"


def test_the_image_records_the_plugin_build_id_its_plugin_was_built_from():
    stage = DOCKERFILE[DOCKERFILE.index(" AS plugin-build"):DOCKERFILE.index("FROM technitium\n")]
    assert "COPY dns-plugin/tools/plugin-build-id.sh /tools/plugin-build-id.sh" in stage
    assert stage.index("RUN sh /tools/plugin-build-id.sh /src > /plugin-build-id") < stage.index("RUN dotnet publish")
    assert "COPY --from=plugin-build /plugin-build-id /opt/optigate/dns-app/.build-id" in DOCKERFILE


def test_every_switch_installs_the_targets_plugin_before_it_starts():
    """A switch and a rollback start Technitium only through run_with_watchdog's one start
    line, after installing that version's plugin."""
    def body(name: str) -> str:
        start = ENTRYPOINT.index(f"{name}() {{")
        return ENTRYPOINT[start:ENTRYPOINT.index("\n}\n", start)]

    for name in ("begin_switch", "roll_back"):
        assert body(name).index("use_version") < body(name).index("install_plugin"), name
    lines = ENTRYPOINT.splitlines()
    assert lines.index("select_version") < lines.index("install_plugin")
    assert _functions_that_start_technitium(ENTRYPOINT) == {"bootstrap", "run_with_watchdog"}
