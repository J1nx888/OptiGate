"""granite-guardian-hap-38m on the box (internal #534 step 4d; android
device/ToxicTextScorer.kt): the chance a text is hate, abuse or profanity.
The same files the box serves the phones, from its models volume, each
checked against the SHA-256 the volume's shipped.json gives it."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from safety_worker.tokenizer import ByteLevelBpe


class ModelFolder:
    """The box's models volume: each file named by its SHA-256, listed in shipped.json."""

    _SHIPPED = "shipped.json"
    _CHUNK_BYTES = 1024 * 1024

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def path(self, name: str) -> Path | None:
        """The named file, only when it's there and its SHA-256 matches; None otherwise."""
        try:
            listed = json.loads((self._folder / self._SHIPPED).read_text(encoding="utf-8"))["files"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        for item in listed:
            if isinstance(item, dict) and item.get("file") == name:
                path = self._folder / str(item.get("sha256", ""))
                return path if path.is_file() and self._digest(path) == item["sha256"] else None
        return None

    def _digest(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while chunk := source.read(self._CHUNK_BYTES):
                digest.update(chunk)
        return digest.hexdigest()


class AbuseModel:

    MODEL_FILE = "hap-38m-int8.onnx"
    # RoBERTa's 514 positions, less the two offsets it reserves.
    _MAX_TOKENS = 512
    _TOXIC = 1
    _THREADS = 1

    def __init__(self, session, tokenizer: ByteLevelBpe) -> None:
        self._session = session
        self._tokenizer = tokenizer

    @classmethod
    def load(cls, folder: ModelFolder) -> "AbuseModel | None":
        """None when a file is missing or wrong: the word list still judges then."""
        model = folder.path(cls.MODEL_FILE)
        vocabulary = folder.path(ByteLevelBpe.VOCABULARY_FILE)
        merges = folder.path(ByteLevelBpe.MERGES_FILE)
        if model is None or vocabulary is None or merges is None:
            return None

        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = cls._THREADS
        options.inter_op_num_threads = cls._THREADS
        session = onnxruntime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        tokenizer = ByteLevelBpe.parse(vocabulary.read_text(encoding="utf-8"), merges.read_text(encoding="utf-8"))
        return cls(session, tokenizer)

    def tokens(self, text: str) -> list[int]:
        ids = self._tokenizer.encode(text)
        return ids if len(ids) <= self._MAX_TOKENS else [*ids[:self._MAX_TOKENS - 1], ids[-1]]

    def toxic(self, text: str) -> float:
        import numpy

        ids = numpy.array([self.tokens(text)], dtype=numpy.int64)
        logits = self._session.run(None, {"input_ids": ids, "attention_mask": numpy.ones_like(ids)})[0][0]
        return self._softmax([float(value) for value in logits])[self._TOXIC]

    @staticmethod
    def _softmax(values: list[float]) -> list[float]:
        top = max(values)
        exponents = [math.exp(value - top) for value in values]
        total = sum(exponents)
        return [value / total for value in exponents]
