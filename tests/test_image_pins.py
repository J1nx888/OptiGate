"""Every image is built from pinned inputs (internal #463): each Dockerfile's base
images by index digest, and the Python images' pip packages by version and
SHA-256, so a rebuild installs exactly what was tested."""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

DOCKERFILES = sorted(
    path for path in REPO.rglob("Dockerfile")
    if "node_modules" not in path.parts and ".git" not in path.parts
)

HASHED_REQUIREMENTS = (
    "controller/requirements.txt", "dashboard/requirements.txt", "safety-worker/requirements.txt", "requirements-dev.txt",
)

FROM_LINE = re.compile(r"^FROM\s+(\S+)", re.M)
COPY_FROM = re.compile(r"^COPY\s+--from=(\S+)", re.M)
STAGE_NAME = re.compile(r"^FROM\s+\S+\s+AS\s+(\S+)", re.M | re.I)
PINNED_LINE = re.compile(r"^([a-z0-9_.-]+)==([0-9][^ ]*)( ; [^-]+)?( --hash=sha256:[0-9a-f]{64})+$")


def _relative(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=_relative)
def test_every_base_image_is_pinned_by_digest(dockerfile):
    text = dockerfile.read_text(encoding="utf-8")
    stages = set(STAGE_NAME.findall(text))

    # COPY --from=<image> pulls an image too (the CA bundle, pre-2.0 review).
    for image in FROM_LINE.findall(text) + COPY_FROM.findall(text):
        if image in stages:
            continue
        assert re.search(r"@sha256:[0-9a-f]{64}$", image), f"{_relative(dockerfile)}: {image} has no digest"


@pytest.mark.parametrize("requirements", HASHED_REQUIREMENTS)
def test_every_pip_package_is_pinned_by_version_and_hash(requirements):
    lines = [
        line.strip() for line in (REPO / requirements).read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]

    assert lines
    for line in lines:
        assert PINNED_LINE.match(line), f"{requirements}: {line!r} isn't name==version --hash=sha256:..."


def _pins(requirements):
    lines = (REPO / requirements).read_text(encoding="utf-8").splitlines()
    return {match[1]: match[2] for line in lines if (match := PINNED_LINE.match(line.strip()))}


def test_the_tests_run_with_the_dashboards_versions():
    """CI installs both files into one environment."""
    dev, dashboard = _pins("requirements-dev.txt"), _pins("dashboard/requirements.txt")
    shared = dev.keys() & dashboard.keys()
    assert shared and {name: dev[name] for name in shared} == {name: dashboard[name] for name in shared}


def test_the_apk_to_sign_is_never_built_on_a_kept_runner():
    """internal #823: only a run started by hand or a release tag makes one."""
    workflow = (REPO / ".github/workflows/android.yml").read_text(encoding="utf-8")
    (upload,) = re.findall(r"uses: actions/upload-artifact@.*\n\s+if: (.*)", workflow)
    assert upload == "github.event_name == 'workflow_dispatch' || github.ref_type == 'tag'"
    assert "github.repository == 'J1nx888/OptiGate' || github.event_name == 'workflow_dispatch') && 'ubuntu-latest'" in workflow


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=_relative)
def test_pip_installs_require_hashes(dockerfile):
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        if "pip install" in line and " -r " in line:
            assert "--require-hashes" in line, f"{_relative(dockerfile)}: {line.strip()}"
