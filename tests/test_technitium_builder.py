"""technitium-builder (docs/server/technitium.md, "Technitium versions"): its
compose service and image, who mounts the versions volume, and its scripts
run against stub curl, git and dotnet in a temporary tree (Linux only: the
scripts use GNU tar, sort -V and find -print0)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
COMPOSE_TEXT = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load(COMPOSE_TEXT)
SERVICE = COMPOSE["services"]["technitium-builder"]
BUILDER = REPO / "technitium" / "builder"
BUILD_VERSION = (BUILDER / "build-version.sh").read_text(encoding="utf-8")
BUILD_LOOP = (BUILDER / "build-loop.sh").read_text(encoding="utf-8")
ENTRYPOINT_SHARED = (REPO / "technitium" / "lib" / "shared.sh").read_text(encoding="utf-8")
VOLUME = "optigate_technitium_versions"
MOUNT = f"{VOLUME}:/opt/technitium/versions"
BUILD_ID = "c" * 64
KNOWN_SHA = "a" * 64
RUNTIMECONFIG = ('{"runtimeOptions": {"tfm": "net10.0", "frameworks": [{"name": "Microsoft.NETCore.App", '
                 '"version": "10.0.0"}, {"name": "Microsoft.AspNetCore.App", "version": "10.0.0"}]}}')
APP_FILES = {"DnsServerApp.dll": "server", "DnsServerApp.runtimeconfig.json": RUNTIMECONFIG,
             "DnsServerCore.ApplicationCommon.dll": "common", "TechnitiumLibrary.dll": "library",
             "TechnitiumLibrary.Net.dll": "net", "www/index.html": "console"}
KNOWN = ('{\n  "bundled": "15.6.0",\n  "floor": "15.6.0",\n  "releases": [\n    {"version": "15.6.0", '
         '"archive_sha256": "' + KNOWN_SHA + '", "server_commit": "' + "1" * 40 + '", "library_commit": "'
         + "2" * 40 + '"}\n  ]\n}\n')

linux = pytest.mark.skipif(sys.platform != "linux" or shutil.which("sh") is None, reason="needs Linux and sh")

CURL = r'''#!/bin/sh
out=""; url=""
while [ $# -gt 0 ]; do case "$1" in -o) out=$2; shift 2 ;; -*) shift ;; *) url=$1; shift ;; esac; done
v=$(printf '%s' "$url" | sed -n 's|.*/archive/\([^/]*\)/.*|\1|p')
[ -f "$STUB_DIR/archives/$v.tar.gz" ] || { echo "curl: (22) 404" >&2; exit 22; }
cp "$STUB_DIR/archives/$v.tar.gz" "$out"
'''
GIT = r'''#!/bin/sh
if [ "$1" = clone ]; then
  eval "dir=\${$#}"
  tag=""; prev=""
  for a in "$@"; do [ "$prev" = --branch ] && tag=$a; prev=$a; done
  mkdir -p "$dir"; printf '%s\n' "$tag" > "$dir/.tag"; exit 0
fi
if [ "$1" = -C ] && [ "$3" = rev-parse ]; then
  case "$(cat "$2/.tag")" in dns-server-v*) cat "$STUB_DIR/library_commit" ;; *) cat "$STUB_DIR/server_commit" ;; esac
  exit 0
fi
exit 1
'''
DOTNET = r'''#!/bin/sh
case "$1" in
  --version) echo 10.0.100; exit 0 ;;
  build) exit 0 ;;
  publish)
    project=$2; out=""; prev=""
    for a in "$@"; do [ "$prev" = -o ] && out=$a; prev=$a; done
    case "$project" in
      *DnsServerApp.csproj)
        pub=$(dirname "$project")/bin/Release/publish; mkdir -p "$pub/www"
        printf 'server from source' > "$pub/DnsServerApp.dll"
        cp "$STUB_DIR/runtimeconfig.json" "$pub/DnsServerApp.runtimeconfig.json"
        for f in DnsServerCore.ApplicationCommon TechnitiumLibrary TechnitiumLibrary.Net; do printf '%s' "$f" > "$pub/$f.dll"; done
        printf 'console' > "$pub/www/index.html" ;;
      *OptiGate.Dns.App.csproj)
        mkdir -p "$out"
        for f in OptiGate.Dns.App.dll OptiGate.Dns.App.deps.json OptiGate.Dns.Core.dll dnsApp.config; do printf 'plugin %s' "$f" > "$out/$f"; done ;;
    esac
    exit 0 ;;
esac
exit 1
'''


def _function(script: str, name: str) -> str:
    start = script.index(f"{name}() {{")
    return script[start:script.index("\n}\n", start) + 2]


def _tree_sha256(directory: Path) -> str:
    """tree_sha256() in Python: 'sha256  ./path' per regular file, in byte order of the paths, hashed."""
    files = [path for path in directory.rglob("*") if path.is_file() and path.name not in (".sealed", ".optigate.json")]
    lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  ./{path.relative_to(directory).as_posix()}\n"
             for path in sorted(files, key=lambda path: path.relative_to(directory).as_posix().encode())]
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def _archive(path: Path, files: dict, link: bool = False, dotdot: bool = False, absolute: bool = False) -> str:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for name, text in files.items():
            body = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        if link:
            info = tarfile.TarInfo("evil.dll")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tar.addfile(info)
        if dotdot:
            info = tarfile.TarInfo("../escape.txt")
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        if absolute:
            info = tarfile.TarInfo("/etc/optigate-escape.txt")
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
    path.write_bytes(data.getvalue())
    return hashlib.sha256(data.getvalue()).hexdigest()


@pytest.fixture
def tree(tmp_path):
    for name in ("bin", "stub/archives", "builder/plugin/src/OptiGate.Dns.App", "versions/requests",
                 "versions/status", "versions/state", "versions/dns/plugins", "versions/cache"):
        (tmp_path / name).mkdir(parents=True)
    for name, text in (("curl", CURL), ("git", GIT), ("dotnet", DOTNET)):
        (tmp_path / "bin" / name).write_text(text, encoding="utf-8")
        (tmp_path / "bin" / name).chmod(0o755)
    shutil.copy(BUILDER / "build-version.sh", tmp_path / "builder" / "build-version.sh")
    (tmp_path / "builder" / "versions.json").write_text(KNOWN, encoding="utf-8")
    (tmp_path / "builder" / "plugin-build-id").write_text(BUILD_ID + "\n", encoding="utf-8")
    (tmp_path / "builder/plugin/src/OptiGate.Dns.App/OptiGate.Dns.App.csproj").write_text("<Project />", encoding="utf-8")
    (tmp_path / "stub" / "runtimeconfig.json").write_text(RUNTIMECONFIG, encoding="utf-8")
    (tmp_path / "stub" / "server_commit").write_text("3" * 40 + "\n", encoding="utf-8")
    (tmp_path / "stub" / "library_commit").write_text("4" * 40 + "\n", encoding="utf-8")
    return tmp_path


def _run(tree: Path, step: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, STUB_DIR=str(tree / "stub"), PATH=f"{tree / 'bin'}:{os.environ['PATH']}",
               TECHNITIUM_VERSIONS_DIR=str(tree / "versions"), TECHNITIUM_BUILDER_DIR=str(tree / "builder"))
    return subprocess.run(["sh", str(tree / "builder" / "build-version.sh"), step], capture_output=True, text=True,
                          env=env, timeout=120)


def _request(tree: Path, request_id: str, version: str, from_source: bool = False, **extra) -> None:
    body = {"id": request_id, "version": version, "from_source": from_source, "archive_sha256": None,
            "server_commit": None, "library_commit": None}
    body.update(extra)
    (tree / "versions/requests/build.json").write_text(json.dumps(body, sort_keys=True) + "\n", encoding="utf-8")


def _status(tree: Path) -> dict:
    return json.loads((tree / "versions/status/build.json").read_text(encoding="utf-8"))


def _meta(tree: Path, version: str) -> dict:
    return json.loads((tree / "versions/dns" / version / ".optigate.json").read_text(encoding="utf-8"))


def test_the_builder_is_an_unprivileged_interception_service_with_only_its_volume():
    assert SERVICE["build"] == {"context": ".", "dockerfile": "technitium/builder/Dockerfile"}
    assert SERVICE["container_name"] == "optigate-technitium-builder"
    assert SERVICE["restart"] == "unless-stopped"
    assert SERVICE["profiles"] == ["interception"]
    assert not {"network_mode", "ports", "privileged"} & set(SERVICE)
    assert SERVICE["cap_drop"] == ["ALL"]
    assert SERVICE["cap_add"] == ["CHOWN", "SETGID", "SETUID"]
    assert SERVICE["security_opt"] == ["no-new-privileges:true"]
    assert (SERVICE["mem_limit"], SERVICE["cpus"]) == ("2g", 1.0)
    assert "environment" not in SERVICE, "a source build comes only from a request (the owner's rule)"
    assert SERVICE["volumes"] == [MOUNT]


def test_only_technitium_the_builder_and_the_controller_mount_the_versions_volume():
    mounting = {name for name, service in COMPOSE["services"].items()
                if any(str(volume).split(":")[0] == VOLUME for volume in service.get("volumes", []))}
    assert mounting == {"technitium", "technitium-builder", "controller"}
    for name in mounting:
        assert MOUNT in COMPOSE["services"][name]["volumes"], name
    assert VOLUME in COMPOSE["volumes"]
    for name in ("technitium", "technitium-builder"):
        assert not any(str(volume).startswith("optigate_config:") for volume in COMPOSE["services"][name]["volumes"])
    assert "docker.sock" not in COMPOSE_TEXT
    assert "--technitium-versions-dir=/opt/technitium/versions" in COMPOSE["services"]["controller"]["command"]


def test_the_builder_image_builds_the_plugin_like_the_technitium_image():
    builder = (BUILDER / "Dockerfile").read_text(encoding="utf-8")
    technitium = (REPO / "technitium" / "Dockerfile").read_text(encoding="utf-8")
    sdk = re.search(r"^FROM (mcr\.microsoft\.com/dotnet/sdk:10\.0@sha256:[0-9a-f]{64}) AS plugin-build$", technitium,
                    re.M).group(1)
    assert re.findall(r"^FROM\s+(\S+)", builder, re.M) == [sdk]
    assert ("COPY dns-plugin/global.json dns-plugin/Directory.Build.props dns-plugin/Directory.Packages.props "
            "/opt/builder/plugin/") in builder
    assert "COPY dns-plugin/src /opt/builder/plugin/src" in builder
    assert "RUN sh /opt/builder/plugin-build-id.sh /opt/builder/plugin > /opt/builder/plugin-build-id" in builder
    assert "COPY technitium/versions.json /opt/builder/versions.json" in builder
    assert 'ENTRYPOINT ["/opt/builder/build-loop.sh"]' in builder
    assert not re.search(r"^USER\s", builder, re.M), "build-loop.sh starts as root only to create its directories"


def test_the_builder_drops_root_before_it_reads_any_request():
    as_root = BUILD_LOOP.index('if [ "$(id -u)" = 0 ]; then')
    drop = BUILD_LOOP.index('exec setpriv --reuid="$BUILDER_UID" --regid="$BUILDER_UID" --clear-groups '
                            '--inh-caps=-all --no-new-privs "$0" "$@"')
    assert as_root < drop < BUILD_LOOP.index("while :; do")
    assert "BUILDER_UID=1000\n" in BUILD_LOOP
    root_part = BUILD_LOOP[as_root:drop]
    assert "requests" not in root_part and "state" not in root_part and "active" not in root_part


ROOT_WITH_CAPS = pytest.mark.skipif(
    sys.platform != "linux" or not hasattr(os, "geteuid") or os.geteuid() != 0 or shutil.which("setpriv") is None,
    reason="needs Linux, root and setpriv")
STUB_BUILD_VERSION = '''#!/bin/sh
case "$1" in
  announce) id -u > "$TECHNITIUM_VERSIONS_DIR/status/announced" ;;
  next) kill -TERM "$PPID" ;;
esac
'''


@ROOT_WITH_CAPS
def test_the_builder_starts_with_only_its_compose_capabilities():
    """build-loop.sh as root holding only the service's cap_add (CHOWN,
    SETGID, SETUID): no FOWNER or DAC_OVERRIDE, so it can't chmod or write
    into a directory once uid 1000 owns it. First start on an empty volume,
    then a restart."""
    base = Path(tempfile.mkdtemp(dir="/tmp"))
    try:
        base.chmod(0o755)
        shutil.copy(BUILDER / "build-loop.sh", base / "build-loop.sh")
        (base / "build-version.sh").write_text(STUB_BUILD_VERSION, encoding="utf-8")
        for script in ("build-loop.sh", "build-version.sh"):
            (base / script).chmod(0o755)
        versions = base / "versions"
        versions.mkdir(mode=0o755)
        caps = ",".join(f"+{cap.lower()}" for cap in SERVICE["cap_add"])
        command = ["setpriv", f"--bounding-set=-all,{caps}", "--inh-caps=-all", "sh", str(base / "build-loop.sh")]
        env = dict(os.environ, TECHNITIUM_VERSIONS_DIR=str(versions))
        for start in ("first start", "restart"):
            result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=60)
            assert result.returncode == 0, (start, result.stderr)
            assert (versions / "status/announced").read_text().strip() == "1000", start
            for name in ("dns", "dns/plugins", "status", "cache"):
                info = (versions / name).stat()
                assert (info.st_uid, info.st_gid, info.st_mode & 0o777) == (1000, 1000, 0o755), (start, name)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_the_builder_and_the_entrypoint_read_and_hash_alike():
    """A tree hashed two ways would refuse every seal (seal_tree in technitium/lib/versions.sh)."""
    for name in ("json_text", "json_string", "tree_sha256", "runtime_needs"):
        assert _function(BUILD_VERSION, name) == _function(ENTRYPOINT_SHARED, name), name


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_the_scripts_are_valid_sh():
    for script in (BUILDER / "build-loop.sh", BUILDER / "build-version.sh",
                   REPO / "dns-plugin" / "tools" / "plugin-build-id.sh"):
        result = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, (script.name, result.stderr)


@linux
def test_a_release_archive_is_checked_unpacked_and_built_against(tree):
    sha = _archive(tree / "stub/archives/16.0.0.tar.gz", APP_FILES)
    assert _run(tree, "announce").returncode == 0
    builder = json.loads((tree / "versions/status/builder.json").read_text(encoding="utf-8"))
    assert (builder["plugin_build_id"], builder["sdk"]) == (BUILD_ID, "10.0.100")
    _request(tree, "1" * 32, "16.0.0")
    assert _run(tree, "next").returncode == 0
    status = _status(tree)
    meta = _meta(tree, "16.0.0")
    plugin = tree / f"versions/dns/plugins/16.0.0/{BUILD_ID}"
    assert status["state"] == "ready"
    assert (meta["source"], meta["trust"], meta["archive_sha256"]) == ("archive", "first_use", sha)
    assert meta["runtime"] == "Microsoft.NETCore.App/10.0.0 Microsoft.AspNetCore.App/10.0.0"
    assert status["app_sha256"] == meta["tree_sha256"] == _tree_sha256(tree / "versions/dns/16.0.0")
    assert status["plugin_sha256"] == _tree_sha256(plugin) and status["plugin_build_id"] == BUILD_ID
    assert sorted(path.name for path in plugin.iterdir()) == [
        ".optigate.json", "OptiGate.Dns.App.deps.json", "OptiGate.Dns.App.dll", "OptiGate.Dns.Core.dll", "dnsApp.config"]
    assert not (tree / "versions/cache/work" / ("1" * 32)).exists()
    assert (tree / "versions/status/build.log").exists()
    _request(tree, "2" * 32, "16.0.0", archive_sha256=sha)
    _run(tree, "next")
    assert _status(tree)["state"] == "ready"
    assert any("already built" in line for line in _status(tree)["log_tail"])
    # Build from source replaces the archive build; an archive request then takes the source build.
    archive_tree = _status(tree)["app_sha256"]
    _request(tree, "c" * 32, "16.0.0", from_source=True, server_commit="3" * 40, library_commit="4" * 40)
    _run(tree, "next")
    assert (_status(tree)["state"], _meta(tree, "16.0.0")["source"], _meta(tree, "16.0.0")["trust"]) == (
        "ready", "source", "tags")
    assert _status(tree)["app_sha256"] == _tree_sha256(tree / "versions/dns/16.0.0") != archive_tree
    assert not list((tree / "versions/cache").glob("src/*"))
    _request(tree, "d" * 32, "16.0.0")
    _run(tree, "next")
    assert any("already built" in line for line in _status(tree)["log_tail"])
    assert _meta(tree, "16.0.0")["source"] == "source"


@linux
def test_a_checksum_mismatch_fails_the_build_with_a_hint_and_never_falls_back(tree):
    _archive(tree / "stub/archives/16.0.0.tar.gz", APP_FILES)
    _request(tree, "3" * 32, "16.0.0", archive_sha256="f" * 64, server_commit="3" * 40, library_commit="4" * 40)
    _run(tree, "next")
    status = _status(tree)
    assert status["state"] == "failed"
    assert f"not {'f' * 64} as recorded at its first download" in status["detail"]
    assert "tick Build from source" in status["detail"]
    assert not (tree / "versions/dns/16.0.0").exists()
    assert not any("from its source" in line for line in status["log_tail"])
    (tree / "stub/archives/16.0.0.tar.gz").unlink()
    _request(tree, "4" * 32, "16.0.0")
    _run(tree, "next")
    assert _status(tree)["state"] == "failed"
    assert "the download from download.technitium.com failed" in _status(tree)["detail"]


@linux
def test_archives_with_links_or_dot_dot_are_never_unpacked(tree):
    _archive(tree / "stub/archives/16.0.0.tar.gz", APP_FILES, link=True)
    _request(tree, "5" * 32, "16.0.0")
    _run(tree, "next")
    assert _status(tree)["state"] == "failed" and "it holds links or special files" in _status(tree)["detail"]
    assert any("links or special files" in line for line in _status(tree)["log_tail"])
    assert not (tree / "versions/dns/16.0.0").exists()
    _archive(tree / "stub/archives/16.0.1.tar.gz", APP_FILES, dotdot=True)
    _request(tree, "6" * 32, "16.0.1")
    _run(tree, "next")
    assert _status(tree)["state"] == "failed" and "it holds absolute paths or '..'" in _status(tree)["detail"]
    assert not (tree / "escape.txt").exists() and not (tree / "versions/escape.txt").exists()
    # GNU tar would unpack this one quietly as etc/optigate-escape.txt; the builder refuses it first.
    _archive(tree / "stub/archives/16.0.2.tar.gz", APP_FILES, absolute=True)
    _request(tree, "f" * 32, "16.0.2")
    _run(tree, "next")
    assert _status(tree)["state"] == "failed" and "it holds absolute paths or '..'" in _status(tree)["detail"]
    assert not (tree / "versions/dns/16.0.2").exists()


@linux
def test_the_floor_and_contradicted_known_values_are_refused(tree):
    _request(tree, "7" * 32, "15.5.1")
    _run(tree, "next")
    assert _status(tree)["state"] == "failed" and "older than 15.6.0" in _status(tree)["detail"]
    _request(tree, "8" * 32, "15.6.0", archive_sha256="b" * 64)
    _run(tree, "next")
    assert _status(tree)["state"] == "failed" and "differ from the ones OptiGate knows" in _status(tree)["detail"]
    _request(tree, "9" * 32, "nope")
    _run(tree, "next")
    assert _status(tree)["state"] == "failed"
    # A requested source build checks each tag against the known commit: a moved tag stops it.
    _archive(tree / "stub/archives/15.6.0.tar.gz", APP_FILES)
    _request(tree, "a" * 32, "15.6.0", from_source=True)
    _run(tree, "next")
    assert _status(tree)["state"] == "failed" and f"not {'2' * 40}" in _status(tree)["detail"]
    (tree / "stub/server_commit").write_text("1" * 40 + "\n", encoding="utf-8")
    (tree / "stub/library_commit").write_text("2" * 40 + "\n", encoding="utf-8")
    _request(tree, "b" * 32, "15.6.0", from_source=True)
    _run(tree, "next")
    assert (_status(tree)["state"], _meta(tree, "15.6.0")["source"], _meta(tree, "15.6.0")["trust"]) == (
        "ready", "source", "known")


@linux
def test_old_builds_are_pruned_and_a_build_cut_short_is_reported(tree):
    for offset, version in enumerate(("16.0.0", "16.1.0", "16.2.0", "16.3.0", "16.4.0", "16.5.0")):
        (tree / f"versions/dns/{version}").mkdir()
        (tree / f"versions/dns/{version}/.optigate.json").write_text("{}", encoding="utf-8")
        (tree / f"versions/dns/plugins/{version}/{'d' * 64}").mkdir(parents=True)
        os.utime(tree / f"versions/dns/{version}", (1_700_000_000 + offset, 1_700_000_000 + offset))
    (tree / "versions/state/current").write_text("16.0.0\n", encoding="utf-8")
    (tree / "versions/state/previous").write_text("16.1.0\n", encoding="utf-8")
    _archive(tree / "stub/archives/16.6.0.tar.gz", APP_FILES)
    _request(tree, "e" * 32, "16.6.0")
    _run(tree, "next")
    assert sorted(path.name for path in (tree / "versions/dns").iterdir()) == [
        "16.0.0", "16.1.0", "16.4.0", "16.5.0", "16.6.0", "plugins"]
    assert sorted(path.name for path in (tree / "versions/dns/plugins").iterdir()) == [
        "16.0.0", "16.1.0", "16.4.0", "16.5.0", "16.6.0"]
    assert not (tree / f"versions/dns/plugins/16.0.0/{'d' * 64}").exists()
    status = _status(tree)
    status.update(state="building", id="f" * 32)
    (tree / "versions/status/build.json").write_text(json.dumps(status) + "\n", encoding="utf-8")
    _run(tree, "announce")
    assert _status(tree)["state"] == "failed" and "restarted during this build" in _status(tree)["detail"]


@linux
def test_the_plugin_build_id_ignores_build_outputs_and_follows_the_source(tmp_path):
    root = tmp_path / "dns-plugin"
    (root / "src/A").mkdir(parents=True)
    for name, text in (("global.json", "{}"), ("Directory.Build.props", "<Project />"),
                       ("Directory.Packages.props", "<Project />"), ("src/A/A.cs", "class A {}")):
        (root / name).write_text(text, encoding="utf-8")
    script = REPO / "dns-plugin" / "tools" / "plugin-build-id.sh"

    def build_id() -> str:
        return subprocess.run(["sh", str(script), str(root)], capture_output=True, text=True, check=True).stdout.strip()

    first = build_id()
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    for junk in ("src/A/bin/A.dll", "src/A/obj/project.assets.json"):
        (root / junk).parent.mkdir(parents=True, exist_ok=True)
        (root / junk).write_text("build output", encoding="utf-8")
    assert build_id() == first
    (root / "src/A/A.cs").write_text("class A { }", encoding="utf-8")
    assert build_id() != first
    (root / "Directory.Packages.props").unlink()
    missing = subprocess.run(["sh", str(script), str(root)], capture_output=True, text=True)
    assert missing.returncode == 1 and "Directory.Packages.props is missing" in missing.stderr
