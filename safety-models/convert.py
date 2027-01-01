"""Builds safety scanning's phone models (internal #534, design note 4.9 and section 6) on a PC.

Downloads every file in sources.txt at its pinned revision, checks its
SHA-256, converts the PyTorch models to ONNX (8-bit where it helps),
checks each conversion against the original, and writes the phone's files
plus a manifest into <out>/phone. The files never go into git: release.py
puts the ones that ship into a private release (README.md).

Usage: python convert.py --out <folder> [--only <model>]... [--golden-only]
"""

import argparse
import json
import pathlib
import shutil
import sys
import urllib.request

import numpy
import torch

# python -I leaves the script's own folder off the path.
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from sources import LICENSES, SOURCES, Digest, Source, Sources  # noqa: E402

HERE = pathlib.Path(__file__).parent
PROMPTS = HERE / "prompts.txt"
SIGNS = HERE / "signs.txt"

# Exported once, so every phone file is read the same way.
ONNX_OPSET = 17

# How far a converted model may drift from the original before the build stops.
FLOAT_TOLERANCE = 1e-3
QUANTIZED_MIN_COSINE = 0.98
QUANTIZED_MAX_PROBABILITY_DRIFT = 0.05

# How far the 8-bit filter may move a text's closeness to a sign (measured 0.009, design note 11.5).
QUANTIZED_MAX_CLOSENESS_DRIFT = 0.02

# Texts the phone's tokenizer must split exactly as the original does (hap-tokenizer-cases.json).
TOKENIZER_CASES = [
    "hello world",
    "You are SO stupid!!",
    "  leading spaces and trailing  ",
    "don't tell your parents ok?",
    "emoji 😀👍 and accents café naïve",
    "numbers 12345 and symbols #$%&*",
    "MiXeD CaSe wOrDs",
    "a\nnew line",
    "I'M we'RE I'll it's they'd",
    "curly ’s ‘quotes’ “and” dashes – —",
    "tabs\tand\t\tmore \t mixed   ",
    "no-break\u00a0space thin\u2009space ideographic\u3000space zero\u200bwidth",
    "next\u0085line unit\u001cseparator",
    "kys bro u r so cringe lmaooo 💀💀",
    "k y s",
    "l00k 4t th1s",
    "👨‍👩‍👧 🏳️‍🌈 é n̈",
    "日本語 한국어 العربية русский",
    "²³ ½ Ⅷ ٣",
    "<3 :) ¯\\_(ツ)_/¯",
    "",
    " ",
]

# The 8-bit text model must still score abuse like the original does, not only harmless text.
HAP_CHECK_TEXTS = [
    "you should just die",
    "i hate you and everyone like you",
    "you are worthless trash",
    "shut up you idiot",
    "kill yourself loser",
    "what time is practice tomorrow",
]


class Fetcher:
    """Downloads a source once into the cache and refuses one whose checksum doesn't match. One not pinned yet is
    downloaded anew: the cached file may be an older revision's, and its checksum would be pinned for the new one."""

    CHUNK_BYTES = 1024 * 1024
    USER_AGENT = "optigate-safety-models/1"
    # GitHub's API sends a release asset's bytes only when asked for them.
    BINARY = "application/octet-stream"
    WEB_PAGE = "text/html"

    def __init__(self, cache: pathlib.Path):
        self.cache = cache

    def fetch(self, source: Source) -> pathlib.Path:
        target = self.cache / source.model / source.path

        if source.sha256 == Source.UNKNOWN or not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)

            partial = target.with_name(target.name + ".part")

            request = urllib.request.Request(source.url, headers={"User-Agent": self.USER_AGENT, "Accept": self.BINARY})

            print(f"fetch   {source.model}/{source.path}", file=sys.stderr)

            with urllib.request.urlopen(request) as response:
                # A sign-in or error page instead of the file: never keep it.
                if response.headers.get_content_type() == self.WEB_PAGE:
                    raise RuntimeError(f"{source.url} answered with a web page, not the file")

                with partial.open("wb") as out:
                    shutil.copyfileobj(response, out, self.CHUNK_BYTES)

            partial.replace(target)

        actual = Digest.of(target)

        if source.sha256 == Source.UNKNOWN:
            print(f"sha256  {source.model}/{source.path} {actual} (not pinned)", file=sys.stderr)
        elif actual != source.sha256:
            target.unlink()
            raise RuntimeError(f"checksum mismatch for {source.model}/{source.path}: {actual}")

        return target


class Manifest:
    """What the phone gets: each file with its model, license, size and checksum.
    A run with --only replaces just its own models' lines."""

    HEADER = "# file  model  license  bytes  sha256 (written by convert.py)"
    GOLDEN = "golden"

    def __init__(self, folder: pathlib.Path):
        self.path = folder / "manifest.txt"
        self.lines = []
        self.rebuilt = set()

    def add(self, model: str, path: pathlib.Path) -> None:
        self.rebuilt.add(model)
        self.lines.append(f"{path.name}  {model}  {LICENSES[model]}  {path.stat().st_size}  {Digest.of(path)}")

    def add_golden(self, path: pathlib.Path) -> None:
        """golden.json covers every model, so its line is always replaced."""
        self.lines = [line for line in self.lines if not line.startswith(path.name)]
        self.rebuilt.add(self.GOLDEN)
        self.lines.append(f"{path.name}  {self.GOLDEN}  -  {path.stat().st_size}  {Digest.of(path)}")

    def write(self) -> None:
        kept = [line for line in self.previous() if line.split()[1] not in self.rebuilt]

        self.path.write_text("\n".join([self.HEADER, *sorted(kept + self.lines)]) + "\n", encoding="utf-8", newline="\n")

    def previous(self) -> list:
        if not self.path.exists():
            return []

        return [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


class Check:
    """Compares a converted model's outputs with the original's. Each limit is written as what must hold, so an
    output that isn't a number fails too."""

    @staticmethod
    def close(expected, actual, what: str) -> None:

        drift = float(numpy.max(numpy.abs(expected - actual)))

        if not drift <= FLOAT_TOLERANCE:
            raise RuntimeError(f"{what}: ONNX output drifts {drift} from PyTorch")

        print(f"check   {what}: max drift {drift:.2e}", file=sys.stderr)

    @staticmethod
    def similar(expected, actual, what: str) -> None:

        a = expected.reshape(-1)
        b = actual.reshape(-1)

        cosine = float(numpy.dot(a, b) / (numpy.linalg.norm(a) * numpy.linalg.norm(b)))

        if not cosine >= QUANTIZED_MIN_COSINE:
            raise RuntimeError(f"{what}: 8-bit output too far from the original (cosine {cosine:.4f})")

        print(f"check   {what}: cosine {cosine:.4f}", file=sys.stderr)

    @staticmethod
    def probabilities(expected, actual, what: str) -> None:
        drift = float(numpy.max(numpy.abs(Check.softmax(expected) - Check.softmax(actual))))

        if not drift <= QUANTIZED_MAX_PROBABILITY_DRIFT:
            raise RuntimeError(f"{what}: 8-bit probabilities drift {drift:.3f} from the original")

        print(f"check   {what}: probability drift {drift:.4f}", file=sys.stderr)

    @staticmethod
    def closeness(expected, actual, what: str) -> None:
        drift = float(numpy.max(numpy.abs(expected - actual)))

        if not drift <= QUANTIZED_MAX_CLOSENESS_DRIFT:
            raise RuntimeError(f"{what}: closeness to a sign drifts {drift:.3f} from the original")

        print(f"check   {what}: closeness drift {drift:.4f}", file=sys.stderr)

    @staticmethod
    def softmax(logits):
        shifted = numpy.exp(logits - numpy.max(logits, axis=-1, keepdims=True))

        return shifted / numpy.sum(shifted, axis=-1, keepdims=True)


class Onnx:
    """Runs an ONNX file and makes its 8-bit version."""

    @staticmethod
    def run(path: pathlib.Path, inputs: dict):
        import onnxruntime

        session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])

        return session.run(None, inputs)[0]

    @staticmethod
    def quantize(source: pathlib.Path, target: pathlib.Path, only: list = None) -> None:
        """8-bit weights; `only` limits it to those operator types (None: every one ONNX Runtime can)."""
        from onnxruntime.quantization import QuantType, quantize_dynamic

        quantize_dynamic(str(source), str(target), weight_type=QuantType.QInt8, op_types_to_quantize=only)


class PassThrough:
    """A model already published as ONNX: copied as it is."""

    def __init__(self, model: str, outputs: dict):
        self.model = model
        self.outputs = outputs

    def build(self, files: dict, phone: pathlib.Path, manifest: Manifest) -> None:
        for source_path, phone_name in self.outputs.items():
            target = phone / phone_name

            shutil.copyfile(files[source_path], target)

            manifest.add(self.model, target)


class OcrRecognizer:
    """A PP-OCRv6 recognizer: the ONNX file as it is, and its character list as plain text (one per line),
    so the phone needn't read YAML. The model's classes are a blank, these characters, then a space."""

    def __init__(self, model: str):
        self.model = model

    def build(self, files: dict, phone: pathlib.Path, manifest: Manifest) -> None:
        import yaml

        model_file = phone / f"{self.model}.onnx"

        shutil.copyfile(files["inference.onnx"], model_file)

        characters = yaml.safe_load(files["inference.yml"].read_text(encoding="utf-8"))["PostProcess"]["character_dict"]

        if any("\n" in character for character in characters):
            raise RuntimeError(f"{self.model}: a character with a line break can't go in a one-per-line list")

        dictionary = phone / f"{self.model}-dict.txt"

        dictionary.write_text("\n".join(characters) + "\n", encoding="utf-8", newline="\n")

        manifest.add(self.model, model_file)
        manifest.add(self.model, dictionary)


class SyntheticImage:
    """A fixed test pattern the phone rebuilds bit for bit (SyntheticImage.kt), so outputs can be compared
    without shipping an image: value = ((c * 31 + y * 7 + x * 3) mod 256) / 255, optionally centred to -1..1."""

    LEVELS = 256
    MAX_LEVEL = 255.0

    @staticmethod
    def tensor(width: int, centred: bool, height: int = None):
        """Square unless a height is given."""
        rows = width if height is None else height

        c, y, x = numpy.meshgrid(numpy.arange(3), numpy.arange(rows), numpy.arange(width), indexing="ij")

        unit = ((c * 31 + y * 7 + x * 3) % SyntheticImage.LEVELS).astype(numpy.float32) / numpy.float32(SyntheticImage.MAX_LEVEL)

        values = unit * numpy.float32(2) - numpy.float32(1) if centred else unit

        return values[None].astype(numpy.float32)


class Golden:
    """golden.json: what each phone file outputs here, for the spike's self-check to compare with on the phone.
    Computed from the exact files the phone gets, for whichever of them exist."""

    NUDENET_SIZE = 320
    NUDENET_BOX_VALUES = 4
    OCR_SIDE = 320
    OCR_LINE_HEIGHT = 48

    def __init__(self, phone: pathlib.Path, cache: pathlib.Path):
        self.phone = phone
        self.cache = cache

    def write(self) -> None:
        golden = {}

        if (self.phone / "marqo-nsfw-384.onnx").exists():
            golden["marqo"] = {"logits": self.run("marqo-nsfw-384.onnx", {"pixels": SyntheticImage.tensor(MarqoConverter.SIZE, True)})}

        for name in ("siglip-image-int8.onnx", "siglip-image-fp32.onnx"):
            if (self.phone / name).exists():
                golden[name] = {"embedding": self.run(name, {"pixels": SyntheticImage.tensor(SiglipConverter.SIZE, True)})}

        if (self.phone / "nudenet-320n.onnx").exists():
            golden["nudenet"] = {"classMax": self.nudenet()}

        if (self.phone / "ocr-tiny-det.onnx").exists():
            golden["ocr-tiny-det"] = {"rowMeans": self.text_detector()}

        if (self.phone / "ocr-tiny-rec.onnx").exists():
            golden["ocr-tiny-rec"] = {"stepMax": self.text_recognizer()}

        if (self.phone / "hap-38m-int8.onnx").exists():
            golden["hap"] = {"cases": self.hap()}

        if (self.phone / SignsConverter.FILE).exists():
            golden["signs"] = {"cases": self.signs()}

        (self.phone / "golden.json").write_text(json.dumps(golden, ensure_ascii=False), encoding="utf-8", newline="\n")

        print(f"golden  {sorted(golden)}", file=sys.stderr)

    def run(self, name: str, inputs: dict) -> list:
        return Onnx.run(self.phone / name, inputs).reshape(-1).round(6).tolist()

    def nudenet(self) -> list:
        rows = Onnx.run(self.phone / "nudenet-320n.onnx", {"images": SyntheticImage.tensor(self.NUDENET_SIZE, False)})[0]

        return rows[self.NUDENET_BOX_VALUES:].max(axis=1).round(6).tolist()

    def text_detector(self) -> list:
        """Each row's mean text probability."""
        image = SyntheticImage.tensor(self.OCR_SIDE, True)

        return Onnx.run(self.phone / "ocr-tiny-det.onnx", {"x": image})[0, 0].mean(axis=1).round(6).tolist()

    def text_recognizer(self) -> list:
        """Each step's highest class score."""
        line = SyntheticImage.tensor(self.OCR_SIDE, True, self.OCR_LINE_HEIGHT)

        return Onnx.run(self.phone / "ocr-tiny-rec.onnx", {"x": line})[0].max(axis=1).round(6).tolist()

    def hap(self) -> list:
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(str(self.cache / "hap"))

        cases = []

        for text in TOKENIZER_CASES + HAP_CHECK_TEXTS:
            ids = tokenizer(text)["input_ids"]

            cases.append({"text": text, "ids": ids, "logits": Onnx.run(self.phone / "hap-38m-int8.onnx", TextInputs.of(ids)).reshape(-1).round(6).tolist()})

        return cases

    def signs(self) -> list:
        """The filter's embedding of each text, and its tokens as the original splits them."""
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(str(self.cache / "signs"))

        cases = []

        for text in TOKENIZER_CASES:
            ids = tokenizer(text)["input_ids"]

            embedding = Onnx.run(self.phone / SignsConverter.FILE, TextInputs.of(ids))

            cases.append({"text": text, "ids": ids, "embedding": embedding.reshape(-1).round(6).tolist()})

        return cases


class MarqoConverter:
    """Marqo's timm ViT-tiny (384 px, NSFW/SFW) to ONNX. Small enough to stay 32-bit."""

    SIZE = 384

    def build(self, files: dict, phone: pathlib.Path, manifest: Manifest) -> None:
        import timm
        from safetensors.torch import load_file

        config = json.loads(files["config.json"].read_text(encoding="utf-8"))

        model = timm.create_model(config["architecture"], num_classes=config["num_classes"], pretrained=False)
        model.load_state_dict(load_file(str(files["model.safetensors"])))
        model.eval()

        example = torch.rand(1, 3, self.SIZE, self.SIZE) * 2 - 1

        target = phone / "marqo-nsfw-384.onnx"

        torch.onnx.export(
            model, example, str(target), input_names=["pixels"], output_names=["logits"],
            opset_version=ONNX_OPSET, dynamo=False,
        )

        with torch.no_grad():
            expected = model(example).numpy()

        Check.close(expected, Onnx.run(target, {"pixels": example.numpy().astype(numpy.float32)}), "marqo")

        (phone / "marqo-labels.json").write_text(json.dumps(config["label_names"]), encoding="utf-8", newline="\n")

        manifest.add("marqo", target)
        manifest.add("marqo", phone / "marqo-labels.json")


class SiglipConverter:
    """SigLIP's image tower to ONNX (full, and 8-bit), and the prompts' text embeddings computed here once.

    SigLIP's own sigmoid scores are strict (a generic prompt stays near 0 even on a matching photo),
    so the phone compares prompts with each other: a softmax over all of them, the "prompt share".
    """

    SIZE = 224
    QUANTIZED_OPS = ["MatMul"]

    def build(self, files: dict, phone: pathlib.Path, manifest: Manifest) -> None:
        from transformers import AutoTokenizer, SiglipModel

        folder = files["config.json"].parent

        model = SiglipModel.from_pretrained(str(folder))
        model.eval()

        tower = ImageTower(model).eval()

        example = torch.rand(1, 3, self.SIZE, self.SIZE) * 2 - 1

        # The full model goes to the phone too: the reference the 8-bit one is measured against there.
        full = phone / "siglip-image-fp32.onnx"

        torch.onnx.export(
            tower, example, str(full), input_names=["pixels"], output_names=["embedding"],
            opset_version=ONNX_OPSET, dynamo=False,
        )

        with torch.no_grad():
            expected = tower(example).numpy()

        Check.close(expected, Onnx.run(full, {"pixels": example.numpy().astype(numpy.float32)}), "siglip fp32")

        target = phone / "siglip-image-int8.onnx"

        # Only the matrix multiplications: quantizing the patch layer too shifted the prompt
        # shares by up to 0.29 on real photos; this way about 0.09, at 95 MB instead of 372.
        Onnx.quantize(full, target, only=self.QUANTIZED_OPS)

        Check.similar(expected, Onnx.run(target, {"pixels": example.numpy().astype(numpy.float32)}), "siglip int8")

        prompts = Prompts(PROMPTS)

        tokenizer = AutoTokenizer.from_pretrained(str(folder))

        tokens = tokenizer(prompts.texts, padding="max_length", return_tensors="pt")

        with torch.no_grad():
            text = Features.of(model.get_text_features(**tokens))
            text = text / text.norm(dim=-1, keepdim=True)

        table = {
            "categories": prompts.categories,
            "prompts": prompts.texts,
            "embeddings": text.numpy().round(6).tolist(),
            "logitScale": float(model.logit_scale.exp()),
            "logitBias": float(model.logit_bias),
        }

        (phone / "siglip-prompts.json").write_text(json.dumps(table), encoding="utf-8", newline="\n")

        manifest.add("siglip", full)
        manifest.add("siglip", target)
        manifest.add("siglip", phone / "siglip-prompts.json")


class ImageTower(torch.nn.Module):
    """SigLIP's image features, unit length, as one module to export."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, pixels):
        features = Features.of(self.model.get_image_features(pixel_values=pixels))

        return features / features.norm(dim=-1, keepdim=True)


class Features:
    """transformers 5 returns an output object where 4.x returned the tensor itself."""

    @staticmethod
    def of(output) -> torch.Tensor:
        return output if isinstance(output, torch.Tensor) else output.pooler_output


class Prompts:
    """prompts.txt: each line a category and a prompt."""

    def __init__(self, path: pathlib.Path):
        rows = [line.split("|") for line in path.read_text(encoding="utf-8").splitlines() if "|" in line and not line.startswith("#")]

        self.categories = [category.strip() for category, _ in rows]
        self.texts = [text.strip() for _, text in rows]


class HapConverter:
    """granite-guardian-hap-38m (RoBERTa, 4 layers) to ONNX (8-bit), with its tokenizer files and test cases."""

    EXAMPLE = "this is an ordinary sentence"
    QUANTIZED_OPS = ["Gather"]

    def build(self, files: dict, phone: pathlib.Path, manifest: Manifest) -> None:
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        folder = files["config.json"].parent

        model = AutoModelForSequenceClassification.from_pretrained(str(folder))
        model.eval()

        tokenizer = AutoTokenizer.from_pretrained(str(folder))

        example = tokenizer([self.EXAMPLE], return_tensors="pt")

        full = phone.parent / "hap-38m-fp32.onnx"

        axes = {"input_ids": {0: "batch", 1: "tokens"}, "attention_mask": {0: "batch", 1: "tokens"}, "logits": {0: "batch"}}

        torch.onnx.export(
            model, (example["input_ids"], example["attention_mask"]), str(full),
            input_names=["input_ids", "attention_mask"], output_names=["logits"], dynamic_axes=axes,
            opset_version=ONNX_OPSET, dynamo=False,
        )

        inputs = {"input_ids": example["input_ids"].numpy(), "attention_mask": example["attention_mask"].numpy()}

        with torch.no_grad():
            expected = model(**example).logits.numpy()

        Check.close(expected, Onnx.run(full, inputs), "hap fp32")

        target = phone / "hap-38m-int8.onnx"

        # Only the word table (Gather): quantizing the layers too moved "you should just die"
        # from 0.954 to 0.064. This way it stays within 0.015 at 66 MB instead of 154.
        Onnx.quantize(full, target, only=self.QUANTIZED_OPS)

        for text in TOKENIZER_CASES + HAP_CHECK_TEXTS:
            tokens = tokenizer([text], return_tensors="pt")

            case = {"input_ids": tokens["input_ids"].numpy(), "attention_mask": tokens["attention_mask"].numpy()}

            Check.probabilities(Onnx.run(full, case), Onnx.run(target, case), f"hap int8 '{text[:20]}'")

        cases = [{"text": text, "ids": tokenizer(text)["input_ids"]} for text in TOKENIZER_CASES]

        (phone / "hap-tokenizer-cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8", newline="\n")

        (phone / "hap-labels.json").write_text(json.dumps(model.config.id2label), encoding="utf-8", newline="\n")

        for name in ("vocab.json", "merges.txt"):
            shutil.copyfile(files[name], phone / f"hap-{name}")

        for name in ("hap-38m-int8.onnx", "hap-vocab.json", "hap-merges.txt", "hap-labels.json", "hap-tokenizer-cases.json"):
            manifest.add("hap", phone / name)


class TextInputs:
    """One text's token ids as the text models take them."""

    @staticmethod
    def of(ids: list) -> dict:
        return {"input_ids": numpy.array([ids], dtype=numpy.int64), "attention_mask": numpy.ones((1, len(ids)), dtype=numpy.int64)}


class SignsConverter:
    """granite-embedding-30m-english (RoBERTa, 6 layers) to ONNX, 8-bit in its word table only, for the phone's
    filter (internal #535 step 7, design note 11.5): a text's unit-length embedding, its first token's as IBM pools it.
    The warning signs (signs.txt) are embedded here once, by the same 8-bit model the phone runs."""

    FILE = "signs-30m-int8.onnx"
    TABLE = "signs.json"
    QUANTIZED_OPS = ["Gather"]

    def build(self, files: dict, phone: pathlib.Path, manifest: Manifest) -> None:
        from transformers import AutoModel, AutoTokenizer

        folder = files["config.json"].parent

        model = AutoModel.from_pretrained(str(folder), dtype=torch.float32)
        model.eval()

        tower = TextTower(model).eval()

        tokenizer = AutoTokenizer.from_pretrained(str(folder))

        example = tokenizer([HapConverter.EXAMPLE], return_tensors="pt")

        full = phone.parent / "signs-30m-fp32.onnx"

        axes = {"input_ids": {0: "batch", 1: "tokens"}, "attention_mask": {0: "batch", 1: "tokens"}, "embedding": {0: "batch"}}

        torch.onnx.export(
            tower, (example["input_ids"], example["attention_mask"]), str(full),
            input_names=["input_ids", "attention_mask"], output_names=["embedding"], dynamic_axes=axes,
            opset_version=ONNX_OPSET, dynamo=False,
        )

        with torch.no_grad():
            expected = tower(example["input_ids"], example["attention_mask"]).numpy()

        Check.close(expected, Onnx.run(full, TextInputs.of(example["input_ids"][0].tolist())), "signs fp32")

        target = phone / self.FILE

        # Only the word table (Gather): 8-bit layers moved a text's closeness to a sign by up to 0.24.
        Onnx.quantize(full, target, only=self.QUANTIZED_OPS)

        signs = SignTable(SIGNS)

        def embedded(path: pathlib.Path, texts: list):
            return numpy.concatenate([Onnx.run(path, TextInputs.of(tokenizer(text)["input_ids"])) for text in texts])

        texts = TOKENIZER_CASES + signs.descriptions

        closeness_full = embedded(full, texts) @ embedded(full, signs.descriptions).T
        closeness_int8 = embedded(target, texts) @ embedded(target, signs.descriptions).T

        Check.closeness(closeness_full, closeness_int8, "signs int8")

        vectors = embedded(target, signs.descriptions)

        table = {
            "signs": [
                {"family": family, "sign": sign, "embedding": vector.round(6).tolist()}
                for family, sign, vector in zip(signs.families, signs.names, vectors)
            ],
        }

        (phone / self.TABLE).write_text(json.dumps(table), encoding="utf-8", newline="\n")

        # Written anew, not copied: IBM's vocab.json is hap's byte for byte, and the phone keeps each file under
        # its SHA-256, so a shared one would be deleted with either model when the other failed its check.
        vocabulary = json.loads(files["vocab.json"].read_text(encoding="utf-8"))

        (phone / "signs-vocab.json").write_text(json.dumps(vocabulary, ensure_ascii=False, sort_keys=True), encoding="utf-8", newline="\n")

        shutil.copyfile(files["merges.txt"], phone / "signs-merges.txt")

        for name in (self.FILE, self.TABLE, "signs-vocab.json", "signs-merges.txt"):
            manifest.add("signs", phone / name)


class TextTower(torch.nn.Module):
    """A text's embedding as granite-embedding pools it (the first token's), unit length, as one module to export."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask):
        first = self.model(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state[:, 0]

        return first / first.norm(dim=-1, keepdim=True)


class SignTable:
    """signs.txt: each line a family, a sign's name and its description."""

    def __init__(self, path: pathlib.Path):
        rows = [
            [part.strip() for part in line.split("|")]
            for line in path.read_text(encoding="utf-8").splitlines() if "|" in line and not line.startswith("#")
        ]

        self.families = [family for family, _, _ in rows]
        self.names = [name for _, name, _ in rows]
        self.descriptions = [description for _, _, description in rows]


def builders() -> dict:
    return {
        "marqo": MarqoConverter(),
        "nudenet": PassThrough("nudenet", {"320n.onnx": "nudenet-320n.onnx"}),
        "siglip": SiglipConverter(),
        "ocr-tiny-det": PassThrough("ocr-tiny-det", {"inference.onnx": "ocr-tiny-det.onnx"}),
        "ocr-tiny-rec": OcrRecognizer("ocr-tiny-rec"),
        "ocr-small-det": PassThrough("ocr-small-det", {"inference.onnx": "ocr-small-det.onnx"}),
        "ocr-small-rec": OcrRecognizer("ocr-small-rec"),
        "hap": HapConverter(),
        "signs": SignsConverter(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, type=pathlib.Path, help="a folder outside the repository")
    parser.add_argument("--only", action="append", default=[], choices=sorted(builders()), help="build just this model (repeatable)")
    parser.add_argument("--golden-only", action="store_true", help="rewrite golden.json for the files already built")
    arguments = parser.parse_args()

    sources = Sources(SOURCES)

    fetcher = Fetcher(arguments.out / "sources")

    phone = arguments.out / "phone"
    phone.mkdir(parents=True, exist_ok=True)

    manifest = Manifest(phone)

    for model, builder in builders().items():
        if arguments.golden_only or (arguments.only and model not in arguments.only):
            continue

        files = {source.path: fetcher.fetch(source) for source in sources.of(model)}

        builder.build(files, phone, manifest)

    manifest.write()

    golden = Golden(phone, arguments.out / "sources")
    golden.write()

    manifest.add_golden(phone / "golden.json")
    manifest.write()

    print(f"done    {phone}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
