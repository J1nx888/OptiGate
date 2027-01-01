"""safety-models/convert.py: what stops a build of the phone's models. NumPy and PyTorch aren't installed where the
tests run, so plain numbers stand in for the models' outputs."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import math
import operator
import sys
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "safety-models"
NOT_A_NUMBER = math.nan


class _Output(float):
    """A model's output of one value, with the parts of a NumPy array that the checks use."""

    def reshape(self, _shape):
        return self


@pytest.fixture
def convert(monkeypatch):
    numpy = SimpleNamespace(
        abs=abs, dot=operator.mul, exp=math.exp, linalg=SimpleNamespace(norm=abs),
        max=lambda value, **_: value, sum=lambda value, **_: value,
    )
    torch = SimpleNamespace(nn=SimpleNamespace(Module=object), Tensor=object)
    monkeypatch.setitem(sys.modules, "numpy", numpy)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("safety_models_convert", SCRIPTS / "convert.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("check", ["close", "similar", "probabilities", "closeness"])
def test_a_converted_model_that_answers_not_a_number_stops_the_build(convert, check):
    compare = getattr(convert.Check, check)
    compare(_Output(0.5), _Output(0.5), "a model")

    with pytest.raises(RuntimeError, match="a model"):
        compare(_Output(0.5), _Output(NOT_A_NUMBER), "a model")


def _served(monkeypatch, convert, content: bytes) -> None:
    def urlopen(_request):
        response = io.BytesIO(content)
        response.headers = Message()
        response.headers["Content-Type"] = "application/octet-stream"
        return response

    monkeypatch.setattr(convert.urllib.request, "urlopen", urlopen)


def test_a_new_revision_is_downloaded_even_with_the_old_file_in_the_cache(convert, monkeypatch, tmp_path, capsys):
    """README step 2: change the revision, set the checksum to "-", and pin the hash this prints."""
    fetcher = convert.Fetcher(tmp_path)
    old = hashlib.sha256(b"old").hexdigest()
    _served(monkeypatch, convert, b"old")
    fetcher.fetch(convert.Source(f"marqo o/r rev1 model.bin {old}"))

    _served(monkeypatch, convert, b"new")
    target = fetcher.fetch(convert.Source("marqo o/r rev2 model.bin -"))

    assert target.read_bytes() == b"new"
    assert hashlib.sha256(b"new").hexdigest() in capsys.readouterr().err


def test_a_model_name_nobody_knows_is_refused(convert, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["convert.py", "--out", str(tmp_path), "--only", "marqoo"])

    with pytest.raises(SystemExit):
        convert.main()

    assert list(tmp_path.iterdir()) == []
