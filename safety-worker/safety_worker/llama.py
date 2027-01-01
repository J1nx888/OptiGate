"""llama.cpp's server inside the worker (internal #535 step 7, design note 11.5):
started only while there are conversations to judge, on the loopback (the
worker has no network), at the lowest CPU priority, and stopped after.
Its output is thrown away, so no text is ever logged. It answers how
likely the model's next word is "yes" rather than "no"."""
from __future__ import annotations

import http.client
import json
import math
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from safety_worker.transcriber import LOW_PRIORITY


class ServerFailed(Exception):
    """The server didn't start or didn't answer; the message never holds a prompt."""


class LlamaServer:

    PORT = 8091
    THREADS = 2
    CONTEXT_TOKENS = 4096
    # Every prompt is new, so a RAM cache of past prompts only grows (8 GiB by default, past the worker's limit).
    NO_PROMPT_CACHE = ("--cache-ram", "0")
    _HOST = "127.0.0.1"
    _READY_SECONDS = 300.0
    _POLL_SECONDS = 1.0
    _ANSWER_SECONDS = 600.0
    _CANDIDATES = 10
    _YES = "yes"
    _NO = "no"

    def __init__(self, model: str, server: tuple[str, ...] = ("llama-server",),
                 priority: tuple[str, ...] = LOW_PRIORITY,
                 opener: Callable[..., object] = urllib.request.urlopen,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self._model = model
        self._server = server
        self._priority = priority
        self._opener = opener
        self._clock = clock
        self._sleep = sleep
        self._process: subprocess.Popen | None = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        """Returns once the model is loaded."""
        if self.running:
            return
        try:
            self._process = subprocess.Popen(
                [*self._priority, *self._server, "-m", self._model, "-t", str(self.THREADS), "-np", "1",
                 "-c", str(self.CONTEXT_TOKENS), *self.NO_PROMPT_CACHE, "--host", self._HOST, "--port", str(self.PORT)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            raise ServerFailed(f"llama-server didn't start: {type(error).__name__}") from error
        deadline = self._clock() + self._READY_SECONDS
        while self._clock() < deadline:
            if self._process.poll() is not None:
                raise ServerFailed(f"llama-server exit {self._process.returncode}")
            if self._ready():
                return
            self._sleep(self._POLL_SECONDS)
        self.stop()
        raise ServerFailed("llama-server didn't load its model in time")

    def stop(self) -> None:
        if self._process is not None:
            if self._process.poll() is None:
                self._process.kill()
            self._process.wait()
            self._process = None

    def tokens(self, prompt: str) -> int:
        """How many tokens the prompt is, its markers read as the model's own."""
        answer = self._post("/tokenize", {"content": prompt, "add_special": False, "parse_special": True})
        tokens = answer.get("tokens")
        if not isinstance(tokens, list):
            raise ServerFailed("no tokens")
        return len(tokens)

    def p_yes(self, prompt: str) -> float:
        """Yes's share of yes and no, over the model's likeliest next words; " Yes" counts as yes."""
        answer = self._post("/completion", {"prompt": prompt, "n_predict": 1, "n_probs": self._CANDIDATES,
                                            "temperature": 0, "cache_prompt": False})
        try:
            candidates = answer["completion_probabilities"][0]["top_logprobs"]
            chances = [(item["token"].strip().lower(), math.exp(item["logprob"])) for item in candidates]
        except (KeyError, IndexError, TypeError, AttributeError) as error:
            raise ServerFailed("no probabilities") from error
        yes = sum(chance for word, chance in chances if word == self._YES)
        no = sum(chance for word, chance in chances if word == self._NO)
        if yes + no == 0:
            raise ServerFailed("neither yes nor no")
        return yes / (yes + no)

    def _ready(self) -> bool:
        try:
            with self._opener(f"http://{self._HOST}:{self.PORT}/health", timeout=self._POLL_SECONDS) as response:
                return response.status == 200
        except (OSError, urllib.error.URLError):
            return False

    def _post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(f"http://{self._HOST}:{self.PORT}{path}", json.dumps(body).encode("utf-8"),
                                         {"Content-Type": "application/json"})
        try:
            with self._opener(request, timeout=self._ANSWER_SECONDS) as response:
                answer = json.load(response)
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException) as error:
            raise ServerFailed(f"{path} failed: {type(error).__name__}") from error
        if not isinstance(answer, dict):
            raise ServerFailed(f"{path} answered something else")
        return answer
