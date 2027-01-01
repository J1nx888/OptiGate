"""Each integration folder's tests (integrations/<name>/tests/) use the
main suite's fixtures and setup: tests/conftest.py, loaded here under a
name of its own (docs/architecture/integration-folders.md).

A folder's modules are imported as og_integrations.<name>.<part>
(common/integration_folders.py), the way the running code loads them.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_MAIN = Path(__file__).resolve().parent.parent / "tests" / "conftest.py"
_spec = importlib.util.spec_from_file_location("og_main_conftest", _MAIN)
_main = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _main
_spec.loader.exec_module(_main)
# The main suite's helpers (api_factories ...) sit next to its conftest.
sys.path.insert(0, str(_MAIN.parent))

globals().update({name: value for name, value in vars(_main).items() if not name.startswith("__")})
