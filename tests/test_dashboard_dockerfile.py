"""dashboard/Dockerfile must copy every local module dashboard.py (and
the webapi/services packages) import. Regression guard for the flat /app
layout (spa/steps/03-api-foundation.md)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DASHBOARD = REPO / "dashboard"
DOCKERFILE = (DASHBOARD / "Dockerfile").read_text(encoding="utf-8")


def _imported_top_level_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def _python_sources() -> list[Path]:
    """Every module the image runs: the ones the Dockerfile copies by
    name (each can import another local module, as block_page_server.py
    imports landing_page.py) and the two packages."""
    copied = re.findall(r"dashboard/([A-Za-z0-9_]+)\.py", DOCKERFILE)
    sources = [DASHBOARD / f"{name}.py" for name in sorted(set(copied))]
    for package in ("services", "webapi"):
        sources += sorted((DASHBOARD / package).glob("*.py"))
    return sources


def test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image():
    copied_files = set(re.findall(r"dashboard/([A-Za-z0-9_]+)\.py", DOCKERFILE))
    missing = []
    for source in _python_sources():
        for name in _imported_top_level_names(source):
            if (DASHBOARD / f"{name}.py").is_file() and name not in copied_files:
                missing.append(f"{source.name} imports {name}")
    assert not missing, "not copied by dashboard/Dockerfile: " + ", ".join(missing)


def test_services_and_webapi_packages_are_copied_into_the_image():
    for package in ("services", "webapi"):
        assert f"COPY dashboard/{package} /app/{package}" in DOCKERFILE


# ---- SPA build stage (spa/steps/08-build-deploy-ci.md) ----

def test_the_spa_build_is_copied_into_the_runtime_image():
    assert "COPY --from=spa-build /spa/dist /app/spa_dist" in DOCKERFILE


def test_the_node_build_image_is_pinned_by_digest():
    assert re.search(r"FROM node:\S+@sha256:[0-9a-f]{64} AS spa-build", DOCKERFILE)


def test_the_spa_is_installed_from_the_lockfile_only():
    assert "yarn install --immutable" in DOCKERFILE


def test_the_age_gate_and_script_block_travel_into_the_build():
    """.yarnrc.yml carries the 7-day release-age gate and enableScripts:
    false; it must be copied before the install that relies on it."""
    install = DOCKERFILE.index("yarn install --immutable")
    copy = DOCKERFILE.index("COPY spa/package.json spa/yarn.lock spa/.yarnrc.yml spa/.npmrc ./")
    assert copy < install


def test_secrets_and_host_build_outputs_never_enter_the_build_context():
    ignored = {
        line.strip() for line in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert {".env", ".git", "**/node_modules", "spa/dist", "spa/e2e/.auth"} <= ignored
