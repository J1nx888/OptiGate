#!/usr/bin/env python3
"""Integration folders (internal #152, docs/architecture/integration-folders.md).

An integration can live in its own folder, integrations/<name>/, holding
everything specific to it. Shared code asks here which folders are
present and loads the parts each one has; it never names one. A folder
that isn't there simply adds nothing, so a copy of OptiGate without it
behaves as if the integration never existed.

The parts, each optional except registry.py, and who loads them:

- registry.py: INTEGRATION, its common/integration_registry.Integration
  entry (the folder's name must be its key);
- schema.sql: its own tables, run by db.init_db() after the shared schema;
- proxy.py: decide(), the check for its embedded player's host
  (proxy/authz_helper.py);
- controller.py: TASKS, the periodic work the controller starts
  (FolderTask);
- webapi.py: register(bp), its admin API routes (dashboard/webapi); the
  wording of its message codes is the folder's text.json "server" section.
  Optionally pending_requests(conn), the kids' requests waiting for a
  parent, which /meta reports for the sidebar's mark;
- watch.py: register(bp), its part of the Watch page's API
  (dashboard/watch_page.py);
- kids_api.py: register(bp), its Kids Dashboard routes under
  /kids/api/v1/<name>/ (dashboard/kids_page.py's request_conn(),
  request_device() and harden());
- report.py: REASON_LABELS and UNAPPROVABLE_REASONS, its access_log
  reasons for the Activity page (dashboard/services/report.py;
  the SPA's wording is the folder's text.json "report" section).
  Constants only;
- report_approve.py: REASONS, approve(conn, row, scope) -> Notice, the
  Report's Approve for those of its refusals (dashboard/services/report.py),
  and kid_block(conn, row, user_id), what still refuses one on the Kids
  Dashboard (dashboard/services/kid_home.py);
- kid_tile.py: count(conn, user_id) -> int, a number its Kids Dashboard
  tile shows (dashboard/services/kid_home.py's ServiceTiles; the SPA's
  wording is the folder's text.json "kids" section);
- approved_list.py: SOURCE, the ApprovedSource behind its part of the Kids
  Dashboard's "My Content" (dashboard/services/approved_lists.py), for the
  kinds its entry lists as approved_kinds;
- backup.py: which of its tables and settings a backup carries
  (common/backup.py's FolderBackup) and which settings are secrets
  (common/stored_secrets.py). Constants only: stored_secrets reads it.

The folders sit next to this module in the images (each copies
integrations/ whole) and at the repository root in a checkout.
OG_INTEGRATIONS_DIR points elsewhere; the tests use it for a made-up
integration. Stdlib only: the proxy image has no pip.
"""
from __future__ import annotations

import importlib
import os
import re
import sys
import types
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENV_DIR = "OG_INTEGRATIONS_DIR"

# A folder's name is the integration's key and a Python package name.
_NAME = re.compile(r"[a-z][a-z0-9_]*\Z")


@dataclass(frozen=True)
class FolderTask:
    """One periodic job of an integration folder (its controller.py's
    TASKS), started and stopped with the controller's own."""
    # Its name in the event log (system_events), e.g. "example_poll".
    source: str
    # What the log says when a run fails; one %s for the error.
    failure: str
    # run_loop(on_error=, on_success=) starts the job on its own thread
    # and connection and returns something with stop(), as yt_sync's does.
    run_loop: Callable[..., Any]


class IntegrationFolders:
    """The integration folders under one directory, and their parts."""

    # The package the folders are imported under, so a folder's modules
    # can import each other (`from . import registry`) and never clash
    # with a shared module of the same name.
    PACKAGE = "og_integrations"

    def __init__(self, root: Path | None):
        self.root = root

    @classmethod
    def from_environment(cls) -> IntegrationFolders:
        configured = os.environ.get(ENV_DIR)
        if configured:
            return cls(Path(configured))
        here = Path(__file__).resolve().parent
        for candidate in (here / "integrations", here.parent / "integrations"):
            if candidate.is_dir():
                return cls(candidate)
        return cls(None)

    def names(self) -> tuple[str, ...]:
        """The integrations present, by name: every folder with a
        registry.py, sorted."""
        if self.root is None or not self.root.is_dir():
            return ()
        return tuple(sorted(
            path.name for path in self.root.iterdir()
            if path.is_dir() and _NAME.match(path.name) and (path / "registry.py").is_file()
        ))

    def files(self, filename: str) -> list[Path]:
        """Each integration's `filename`, where it has one, by name."""
        return [self.root / name / filename for name in self.names() if (self.root / name / filename).is_file()]

    def modules(self, part: str) -> list[tuple[str, types.ModuleType]]:
        """Each integration's module `part` (registry, proxy ...), where it
        has one, by name. A part that fails to import raises: a broken
        integration must not start half-loaded."""
        found = []
        for name in self.names():
            if (self.root / name / f"{part}.py").is_file():
                found.append((name, importlib.import_module(f"{self._package()}.{name}.{part}")))
        return found

    def _package(self) -> str:
        package = sys.modules.get(self.PACKAGE)
        if package is None or list(getattr(package, "__path__", [])) != [str(self.root)]:
            # Another directory's modules must not answer for this one's.
            for loaded in [n for n in sys.modules if n.startswith(self.PACKAGE + ".")]:
                del sys.modules[loaded]
            package = types.ModuleType(self.PACKAGE)
            package.__path__ = [str(self.root)]
            sys.modules[self.PACKAGE] = package
        return self.PACKAGE


FOLDERS = IntegrationFolders.from_environment()
