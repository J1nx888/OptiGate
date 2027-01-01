"""The safety worker's loop (internal #534 step 4d, design note 7.3): waits for
the dashboard's one job, transcribes the video's sound, judges its lines,
and answers. It keeps a heartbeat so the dashboard knows it's there, and
gives no reason that holds any of the video's words. Beside it, a thread
judges the conversations the phones' filters let through (internal #535 step 7,
design note 11.5).

    python3 -m safety_worker.main
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from safety_worker.abuse import AbuseModel, ModelFolder
from safety_worker.conversation import GuardianPrompt
from safety_worker.conversation_judge import ConversationJudge, ConversationThread
from safety_worker.heard import TranscriptJudge
from safety_worker.jobs import ConversationFolder, Job, JobFolder
from safety_worker.llama import LlamaServer
from safety_worker.sealed import SealedVideo
from safety_worker.transcriber import Failed, NoSound, Stopped, Transcriber, Watch
from safety_worker.word_list import WordList

log = logging.getLogger("safety_worker")

JOBS = Path(os.environ.get("SAFETY_JOBS_DIR", "/safety-jobs"))
MEDIA = Path(os.environ.get("SAFETY_MEDIA_DIR", "/safety-media"))
MODELS = Path(os.environ.get("SAFETY_MODELS_DIR", "/models"))
WORDS = Path(os.environ.get("SAFETY_WORDS", "/opt/worker/words.txt"))
WHISPER_MODEL = os.environ.get("SAFETY_WHISPER_MODEL", "/opt/worker/ggml-small.en-q8_0.bin")
GUARDIAN_MODEL = os.environ.get("SAFETY_GUARDIAN_MODEL", "/opt/worker/granite-guardian-3.3-8b-Q4_K_M.gguf")
IDLE_SECONDS = 2.0


class Worker:

    def __init__(self, folder: JobFolder, media: Path, transcriber: Transcriber, judge: TranscriptJudge,
                 abuse_model: bool) -> None:
        self._folder = folder
        self._media = media
        self._transcriber = transcriber
        self._judge = judge
        self._abuse_model = abuse_model

    def once(self) -> bool:
        """Does the waiting job, if any; True when there was one."""
        self._folder.beat()
        try:
            job = self._folder.job()
        except ValueError:
            self._folder.refuse()
            return True
        if job is None:
            return False
        self._folder.answer(job, self._done(job))
        return True

    def _done(self, job: Job) -> dict:
        watch = Watch(lambda: self._folder.still_wanted(job), self._folder.paused, self._folder.beat)
        try:
            segments = self._transcriber.segments(SealedVideo(self._media, job).parts(), watch)
        except NoSound:
            return {"error": "no_sound"}
        except Stopped:
            return {"error": "stopped"}
        except Failed as error:
            log.warning("safety worker: job %s failed: %s", job.id, error)
            return {"error": "failed"}
        judged = self._judge.judged(segments)
        return {"segments": [segment.to_json() for segment in judged], "abuse_model": self._abuse_model}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    words = WordList.parse(WORDS.read_text(encoding="utf-8"))
    abuse = AbuseModel.load(ModelFolder(MODELS))
    if abuse is None:
        log.warning("safety worker: the abuse model isn't on the models volume; the word list judges alone")
    judge = TranscriptJudge(words, None if abuse is None else abuse.toxic)
    worker = Worker(JobFolder(JOBS), MEDIA, Transcriber(WHISPER_MODEL), judge, abuse is not None)
    conversations = ConversationJudge(ConversationFolder(JOBS), LlamaServer(GUARDIAN_MODEL), GuardianPrompt())
    ConversationThread(conversations, IDLE_SECONDS).start()
    log.info("safety worker: ready")
    while True:
        if not worker.once():
            time.sleep(IDLE_SECONDS)


if __name__ == "__main__":
    main()
