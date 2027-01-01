"""Each integration folder's parts load in the image that runs them, with
only the code that image ships (common/integration_folders.py).

The other folder tests run with every service's code importable, so they
can't see a folder part reaching for another service's modules. On
2026-11-27 a folder's controller.py imported the dashboard's `services`
package: the controller image has none, and the controller crashed on
start in production (internal #140)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

# The image, the source directories its Dockerfile copies into its
# module path, and the folder parts it loads (each registry.py comes with
# integration_registry, which both import).
IMAGES = {
    "controller": (("common", "controller"), ("controller",)),
    "proxy": (("common", "proxy"), ("proxy",)),
}

PROBE = """
import json, sys
import integration_registry, integration_folders
print(json.dumps([name for part in sys.argv[1:] for name, _ in integration_folders.FOLDERS.modules(part)]))
"""


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_every_folder_part_loads_with_only_what_its_image_ships(tmp_path, image):
    dirs, parts = IMAGES[image]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(REPO / d) for d in dirs),
               OG_INTEGRATIONS_DIR=str(REPO / "integrations"), OG_DB_PATH=str(tmp_path / "probe.db"),
               OG_SECRETS_KEY_PATH=str(tmp_path / "stored-secrets.key"))
    result = subprocess.run([sys.executable, "-c", PROBE, *parts], env=env, capture_output=True, text=True,
                            timeout=120, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout.strip().splitlines()[-1])
    assert loaded, "no folder parts were found"
