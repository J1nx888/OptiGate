"""Puts the box's safety scanning model files into its models volume (internal #534, README.md).

Every box file in shipped.json is checked in --from (size and SHA-256), then
copied into the volume under its SHA-256, which is the name the phone asks
for, and shipped.json itself after them: the dashboard serves only the files
the volume's shipped.json names, so a new set takes effect without a rebuild.
Files the current set doesn't name are removed: the box serves only what it
ships. Runs on the box, from the checkout, as an account in the docker
group; the volume is written through the dashboard's own image. The volume
and the image are the running dashboard's (internal #730: a checkout's folder name
is part of both, so no one name fits every box). setup.sh runs it too.

Usage: python3 safety-models/install_box.py --from <folder> [--volume name] [--image name]
"""

import argparse
import pathlib
import shlex
import subprocess
import sys

# python -I leaves the script's own folder off the path.
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from shipped import Shipped  # noqa: E402

# The container whose models volume and image are used, and where it mounts
# the volume (docker-compose.yml; dashboard/services/safety_models.py).
DASHBOARD = "optigate-dashboard"
MOUNT = "/models"
# Where the dashboard reads the set from.
MANIFEST = "shipped.json"


class Dashboard:
    """The running dashboard container: its models volume and its image."""

    VOLUME_FORMAT = "{{range .Mounts}}{{if eq .Destination \"" + MOUNT + "\"}}{{.Name}}{{end}}{{end}}"
    IMAGE_FORMAT = "{{.Config.Image}}"

    @classmethod
    def volume(cls) -> str:
        return cls._inspect(cls.VOLUME_FORMAT, "its models volume")

    @classmethod
    def image(cls) -> str:
        return cls._inspect(cls.IMAGE_FORMAT, "its image")

    @staticmethod
    def _inspect(template: str, what: str) -> str:
        result = subprocess.run(["docker", "inspect", "-f", template, DASHBOARD], capture_output=True, text=True)
        found = result.stdout.strip()

        if result.returncode != 0 or not found:
            raise RuntimeError(f"no running {DASHBOARD} to take {what} from; start OptiGate, or pass --volume and --image")

        return found


class BoxInstall:
    """The copy into the volume, as one shell script run in a throwaway container."""

    def __init__(self, shipped: Shipped):
        self.files = shipped.of("box")
        self.manifest = shipped.text()

    def missing(self, folder: pathlib.Path) -> list:
        return [item.file for item in self.files if not item.matches(folder / item.file)]

    def script(self) -> str:
        keep = " ".join([*(shlex.quote(item.sha256) for item in self.files), MANIFEST])

        copies = [
            f"cp /in/{shlex.quote(item.file)} /models/{item.sha256}.part && mv /models/{item.sha256}.part /models/{item.sha256}"
            for item in self.files
        ]

        prune = f'for f in /models/*; do [ -e "$f" ] || continue; case " {keep} " in *" ${{f##*/}} "*) ;; *) rm -f "$f";; esac; done'

        manifest = f"printf %s {shlex.quote(self.manifest)} > /models/{MANIFEST}.part && mv /models/{MANIFEST}.part /models/{MANIFEST}"

        return " && ".join(["set -e", *copies, manifest, prune, "ls -l /models"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="folder", required=True, type=pathlib.Path)
    parser.add_argument("--volume", help=f"default: {DASHBOARD}'s volume at {MOUNT}")
    parser.add_argument("--image", help=f"default: {DASHBOARD}'s image")
    arguments = parser.parse_args()

    install = BoxInstall(Shipped.read())

    missing = install.missing(arguments.folder)

    if missing:
        print(f"not as shipped, nothing installed: {', '.join(missing)}", file=sys.stderr)
        return 1

    folder = arguments.folder.resolve()
    volume = arguments.volume or Dashboard.volume()
    image = arguments.image or Dashboard.image()

    subprocess.run(
        ["docker", "run", "--rm", "--user", "0", "--entrypoint", "sh", "-v", f"{volume}:/models",
         "-v", f"{folder}:/in:ro", image, "-c", install.script()],
        check=True,
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
