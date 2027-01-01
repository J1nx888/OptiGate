"""Judging the conversations the dashboard leaves (internal #535 step 7, design
note 11.5): for each window, oldest first, how likely each of its risks is. The
model is loaded only while windows wait, and let go once none do or the
box needs its cores. A verdict holds numbers only, never a text."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from safety_worker.conversation import RISKS, GuardianPrompt, Risk, Window
from safety_worker.jobs import ConversationFolder
from safety_worker.llama import LlamaServer, ServerFailed

log = logging.getLogger("safety_worker")


class ConversationJudge:

    # Room for the model's one-word answer.
    _ANSWER_TOKENS = 8

    def __init__(self, folder: ConversationFolder, server: LlamaServer, prompt: GuardianPrompt,
                 risks: tuple[Risk, ...] = RISKS) -> None:
        self._folder = folder
        self._server = server
        self._prompt = prompt
        self._risks = risks

    def once(self) -> bool:
        """Answers the oldest waiting window; True when there was one."""
        if self._folder.paused():
            self._server.stop()
            return False

        token = self._folder.next()
        if token is None:
            self._server.stop()
            return False

        try:
            window = self._folder.window(token)
        except ValueError:
            self._folder.answer(token, {"error": "bad_window"})
            return True

        try:
            self._server.start()
            self._folder.answer(token, {"risks": {risk.category: self._p_yes(window, risk) for risk in self._risks
                                                  if risk.category in window.risks}})
        except ServerFailed as error:
            log.warning("safety worker: a conversation couldn't be judged: %s", error)
            self._server.stop()
            self._folder.answer(token, {"error": "failed"})
        return True

    def _p_yes(self, window: Window, risk: Risk) -> float:
        return self._server.p_yes(self._fitted(window, risk))

    def _fitted(self, window: Window, risk: Risk) -> str:
        """The prompt with as many of its texts as the model reads at once, always the one that tripped the filter."""
        for count in range(len(window.lines), 0, -1):
            prompt = self._prompt.prompt(window.around(count), risk)
            if self._server.tokens(prompt) <= LlamaServer.CONTEXT_TOKENS - self._ANSWER_TOKENS:
                return prompt
        raise ServerFailed("one text is longer than the model reads")


class ConversationThread(threading.Thread):
    """Runs the judge beside the video jobs, so a conversation never waits for a transcript."""

    def __init__(self, judge: ConversationJudge, idle_seconds: float,
                 wait: Callable[[float], bool] | None = None) -> None:
        super().__init__(name="conversations", daemon=True)
        self._judge = judge
        self._idle_seconds = idle_seconds
        self._wait = wait or threading.Event().wait

    def run(self) -> None:
        while True:
            try:
                busy = self._judge.once()
            except Exception:
                log.exception("safety worker: a conversation round failed")
                busy = False
            if not busy:
                self._wait(self._idle_seconds)
