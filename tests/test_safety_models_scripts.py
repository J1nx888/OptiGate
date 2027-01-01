"""The safety-models scripts that build, publish and install the set of
safety scanning model files (internal #534, safety-models/README.md)."""
from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "safety-models"
sys.path.insert(0, str(SCRIPTS))

from install_box import BoxInstall  # noqa: E402
from shipped import ShipList, Shipped, ShippedFile  # noqa: E402


def _script(name: str):
    """Loaded under its own name: the internal publishing tools has a release.py too."""
    spec = importlib.util.spec_from_file_location(f"safety_models_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


Release = _script("release").Release

MODEL = b"model bytes " * 100
APK_FILE = b"apk only"


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _built(folder: Path, files: dict[str, bytes]) -> None:
    """What convert.py writes: the files and a manifest of them."""
    folder.mkdir(exist_ok=True)
    lines = ["# file  model  license  bytes  sha256 (written by convert.py)"]
    for name, content in files.items():
        (folder / name).write_bytes(content)
        lines.append(f"{name}  {name.split('.')[0]}  Apache-2.0  {len(content)}  {_digest(content)}")
    (folder / "manifest.txt").write_text("\n".join(lines) + "\n")


def _ship_list(tmp_path: Path, places: dict[str, str]) -> ShipList:
    path = tmp_path / "ship.txt"
    path.write_text("# file  where\n" + "".join(f"{name}  {where}\n" for name, where in places.items()))
    return ShipList(path)


def test_a_release_lists_each_file_where_it_goes(tmp_path):
    built = tmp_path / "phone"
    _built(built, {"marqo.onnx": APK_FILE, "siglip.onnx": MODEL, "hap.onnx": b"not shipped yet"})

    shipped = Release("models-2", built, _ship_list(tmp_path, {"marqo.onnx": "apk", "siglip.onnx": "box"}), "o/r").plan()

    assert shipped.release == "models-2"
    assert [(f.file, f.where, f.size, f.sha256) for f in shipped.files] == [
        ("marqo.onnx", "apk", len(APK_FILE), _digest(APK_FILE)),
        ("siglip.onnx", "box", len(MODEL), _digest(MODEL)),
    ]


def test_a_release_refuses_a_file_that_isnt_what_convert_wrote(tmp_path):
    built = tmp_path / "phone"
    _built(built, {"siglip.onnx": MODEL})
    (built / "siglip.onnx").write_bytes(b"changed after the build")

    with pytest.raises(RuntimeError, match="doesn't match"):
        Release("models-2", built, _ship_list(tmp_path, {"siglip.onnx": "box"}), "o/r").plan()


def test_shipped_json_reads_back_as_written(tmp_path):
    shipped = Shipped("models-1", [ShippedFile("siglip.onnx", "siglip", "box", len(MODEL), _digest(MODEL))])
    path = tmp_path / "shipped.json"

    shipped.write(path)

    again = Shipped.read(path)
    assert [f.to_json() for f in again.files] == [f.to_json() for f in shipped.files]


@pytest.mark.parametrize("item", [
    pytest.param(("a.onnx", "m", "phone", 1, _digest(MODEL)), id="unknown-place"),
    pytest.param(("a.onnx", "m", "box", 1, "abc"), id="not-a-digest"),
    pytest.param(("a.onnx", "m", "box", 0, _digest(MODEL)), id="no-size"),
])
def test_a_shipped_file_must_be_whole(item):
    with pytest.raises(ValueError):
        ShippedFile(*item)


def test_two_files_with_one_digest_are_refused():
    """The box and the phone keep each file under its SHA-256 (internal #535 step 7: the filter's vocabulary)."""
    with pytest.raises(ValueError, match="share a SHA-256"):
        Shipped("models-1", [ShippedFile("hap-vocab.json", "hap", "box", len(MODEL), _digest(MODEL)),
                             ShippedFile("signs-vocab.json", "signs", "box", len(MODEL), _digest(MODEL))])


def test_files_not_as_shipped_are_found_before_anything_is_installed(tmp_path):
    shipped = Shipped("models-1", [ShippedFile("siglip.onnx", "siglip", "box", len(MODEL), _digest(MODEL))])
    (tmp_path / "siglip.onnx").write_bytes(b"a different file")

    assert BoxInstall(shipped).missing(tmp_path) == ["siglip.onnx"]


def test_the_box_install_names_each_file_by_its_digest_and_keeps_only_those(tmp_path):
    shipped = Shipped("models-1", [ShippedFile("siglip.onnx", "siglip", "box", len(MODEL), _digest(MODEL))])

    script = BoxInstall(shipped).script()

    assert f"cp /in/siglip.onnx /models/{_digest(MODEL)}.part" in script
    assert f"mv /models/{_digest(MODEL)}.part /models/{_digest(MODEL)}" in script
    assert f" {_digest(MODEL)} " in script
    assert 'rm -f "$f"' in script


def test_the_box_install_writes_shipped_json_last_and_keeps_it():
    shipped = Shipped("models-1", [ShippedFile("siglip.onnx", "siglip", "box", len(MODEL), _digest(MODEL))])

    script = BoxInstall(shipped).script()

    assert script.index("mv /models/shipped.json.part /models/shipped.json") > script.index(f"mv /models/{_digest(MODEL)}.part")
    assert " shipped.json " in script
    assert '"release": "models-1"' in script


def test_the_repository_shipped_json_is_whole():
    shipped = Shipped.read()

    assert shipped.release
    assert {f.where for f in shipped.files} == {"apk", "box"}


# ---- where public installs get the set (internal #730) ----

fetch = _script("fetch")
install_box = _script("install_box")


def test_the_set_comes_from_the_public_repository_by_default():
    assert fetch.REPOSITORY == "J1nx888/OptiGate"


def test_without_a_token_the_download_is_anonymous(monkeypatch):
    for name in fetch.Token.VARIABLES:
        monkeypatch.delenv(name, raising=False)

    def no_gh(*_args, **_kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(fetch.subprocess, "run", no_gh)
    assert fetch.Token.find() is None
    request = fetch.ReleaseAssets("J1nx888/OptiGate", None)._request("https://api.github.com/x", "a/b")
    assert "Authorization" not in request.headers


def test_a_token_is_sent_when_there_is_one(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "t0k")
    assert fetch.Token.find() == "t0k"
    request = fetch.ReleaseAssets("owner/private", "t0k")._request("https://api.github.com/x", "a/b")
    assert request.headers["Authorization"] == "Bearer t0k"


def test_the_box_install_takes_the_running_dashboards_volume_and_image(monkeypatch):
    """internal #730: the folder a box was cloned into is part of both names."""
    seen = []

    def inspect(args, **_kwargs):
        seen.append(args)
        out = "optigate_optigate_models" if "Mounts" in args[3] else "optigate-dashboard"
        return install_box.subprocess.CompletedProcess(args, 0, out + "\n", "")

    monkeypatch.setattr(install_box.subprocess, "run", inspect)
    assert install_box.Dashboard.volume() == "optigate_optigate_models"
    assert install_box.Dashboard.image() == "optigate-dashboard"
    assert all(args[:3] == ["docker", "inspect", "-f"] and args[4] == "optigate-dashboard" for args in seen)
    assert '"/models"' in seen[0][3]


def test_without_a_running_dashboard_the_box_install_says_what_to_pass(monkeypatch):
    monkeypatch.setattr(install_box.subprocess, "run",
                        lambda args, **_k: install_box.subprocess.CompletedProcess(args, 1, "", "No such object"))
    with pytest.raises(RuntimeError, match="--volume and --image"):
        install_box.Dashboard.volume()


def test_every_shipped_model_has_its_licence_notice():
    """internal #730: Apache-2.0 asks for the licence and a note of changes with every copy (the app and the release)."""
    notices = (SCRIPTS.parent / "android/app/src/main/assets/safety/models-licenses.txt").read_text(encoding="utf-8")
    sources = {}
    for line in (SCRIPTS / "sources.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, repo, revision, *_ = line.split()
            sources[name] = (repo, revision)
    models = {item.model for item in Shipped.read().files} - {"golden"}
    for model in sorted(models):
        repo, revision = sources[model]
        name = repo.split("/repos/")[1].split("/releases")[0] if "/repos/" in repo else repo
        assert name in notices, model
        assert revision in notices, model
    assert "Version 2.0, January 2004" in notices and "END OF TERMS AND CONDITIONS" in notices


def test_a_release_the_repository_doesnt_have_is_said_plainly(monkeypatch, tmp_path, capsys):
    """internal #730: before a set goes public, setup.sh showed a traceback here."""
    def missing(self, tag):
        raise fetch.urllib.error.HTTPError("https://api.github.com/x", 404, "Not Found", {}, None)

    monkeypatch.setattr(fetch.ReleaseAssets, "urls", missing)
    monkeypatch.setattr(fetch.Token, "find", classmethod(lambda cls: None))
    monkeypatch.setattr(sys, "argv", ["fetch.py", "--where", "box", "--out", str(tmp_path / "out")])
    assert fetch.main() == 1
    assert "no release models-" in capsys.readouterr().err
