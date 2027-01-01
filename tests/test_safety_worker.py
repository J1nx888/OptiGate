"""The safety worker (internal #534 step 4d, safety-worker/safety_worker): the
phone's word check ported line for line, the tokenizer, the job folder, the
sealed parts it decrypts in memory, and the transcriber's processes; and
the conversation judge (internal #535 step 7): its prompt, its folder, and how it
reads llama.cpp's answer, with a stand-in server. The word lists and texts
here are made up and harmless; the real list is never read by a test."""
from __future__ import annotations

import base64
import http.client
import io
import json
import math
import os
import secrets
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "safety-worker"))

from safety_worker.conversation import BULLYING, GROOMING, GuardianPrompt, Line, Window  # noqa: E402
from safety_worker.conversation_judge import ConversationJudge  # noqa: E402
from safety_worker.heard import Segment, TranscriptJudge  # noqa: E402
from safety_worker.jobs import PART_BYTES, ConversationFolder, Job, JobFolder  # noqa: E402
from safety_worker.llama import LlamaServer, ServerFailed  # noqa: E402
from safety_worker.main import Worker  # noqa: E402
from safety_worker.sealed import SealedVideo  # noqa: E402
from safety_worker.spelling import WordSpelling  # noqa: E402
from safety_worker.tokenizer import ByteLevelBpe  # noqa: E402
from safety_worker.transcriber import Failed, NoSound, Stopped, Transcriber, Watch  # noqa: E402
from safety_worker.word_list import WordList  # noqa: E402

LIST = "\n".join([
    "drugs\tzebra",
    "weapons\tpurple elephant",
    "violence\tthunderstorming",
    "profanity\tbanana",
    "mild\tpickle",
    "except\tzebra crossing",
])


def _words() -> WordList:
    return WordList.parse(LIST)


@pytest.mark.parametrize("text, categories", [
    pytest.param("a zebra ran", {"drugs"}, id="whole-word"),
    pytest.param("zebras ran", set(), id="not-part-of-a-word"),
    pytest.param("Z3BRA!", {"drugs"}, id="digits-for-letters"),
    pytest.param("zeeeebra", {"drugs"}, id="repeated-letters"),
    pytest.param("a purple elephant", {"weapons"}, id="two-words"),
    pytest.param("purpleelephant", {"weapons"}, id="long-entry-joined"),
    pytest.param("thunder storming", {"violence"}, id="long-entry-split"),
    pytest.param("z e b r a", {"drugs"}, id="spelled-out"),
    pytest.param("ze bra", set(), id="short-entry-split-is-an-accident"),
    pytest.param("the zebra crossing", set(), id="inside-an-exception"),
    pytest.param("a pickle", set(), id="mild-flags-nothing"),
    pytest.param("Zébra", {"drugs"}, id="accents"),
])
def test_the_word_list_matches_as_the_phone_does(text, categories):
    assert _words().match(text).categories == categories


def test_swearing_is_left_out_of_what_the_abuse_model_reads():
    assert _words().match("you banana pickle person").clean == "you person"
    assert _words().match("Nothing Here!").clean == "Nothing Here!"


def test_a_list_the_worker_cant_match_is_refused():
    with pytest.raises(ValueError):
        WordList.parse("unknown\tzebra")
    with pytest.raises(ValueError):
        WordList.parse("drugs\tZebra")
    with pytest.raises(ValueError):
        WordList.parse("mild\tpickle")


def test_spelling_folds_marks_only_in_words_with_letters():
    assert WordSpelling("p!ckle 1234").folded()[0] == ["plckle", "1234"]


def test_each_line_and_each_pair_of_lines_is_judged():
    judge = TranscriptJudge(_words(), None)
    lines = [Segment(0, 1000, "a purple"), Segment(1000, 2000, "elephant here"), Segment(2000, 3000, "a zebra")]

    judged = judge.judged(lines)

    assert [segment.categories for segment in judged] == [("weapons",), ("weapons",), ("drugs",)]


def test_the_abuse_model_reads_the_line_without_its_swearing():
    read = []

    def abuse(text: str) -> float:
        read.append(text)
        return 0.95 if "go away" in text else 0.1

    judged = TranscriptJudge(_words(), abuse).judged([Segment(0, 1, "banana go away"), Segment(1, 2, "hello")])

    assert judged[0].categories == ("bullying", "profanity") and judged[1].categories == ()
    assert "go away" in read and not any("banana" in text for text in read)


def _bpe() -> ByteLevelBpe:
    vocabulary = {"<s>": 0, "</s>": 2, "<unk>": 3, "h": 4, "i": 5, "hi": 6, "Ġ": 7, "Ġhi": 8, "!": 9}
    return ByteLevelBpe(vocabulary, ["#version: 0.2", "h i", "Ġ hi"])


def test_the_tokenizer_merges_by_rank_and_wraps_the_text():
    assert _bpe().encode("hi hi!") == [0, 6, 8, 9, 2]
    assert _bpe().encode("hix") == [0, 6, 3, 2]


def test_the_tokenizer_splits_words_as_gpt2_does():
    assert _bpe().encode("") == [0, 2]
    assert _bpe().encode("hi  hi") == [0, 6, 7, 8, 2]


def _job(**changes) -> dict:
    return {"id": 7, "token": "a" * 32, "parts": 2, "part_bytes": PART_BYTES, "size": PART_BYTES + 5,
            "key": base64.b64encode(bytes(32)).decode(), **changes}


@pytest.mark.parametrize("changes", [
    pytest.param({"token": "../etc"}, id="token"),
    pytest.param({"parts": 3}, id="parts-dont-match-size"),
    pytest.param({"part_bytes": 1}, id="part-bytes"),
    pytest.param({"key": base64.b64encode(bytes(16)).decode()}, id="short-key"),
    pytest.param({"key": "not base64!"}, id="key-not-base64"),
    pytest.param({"id": True}, id="id-not-a-number"),
])
def test_only_a_job_the_dashboard_could_write_is_done(changes):
    assert Job.from_json(_job()).parts == 2
    with pytest.raises(ValueError):
        Job.from_json(_job(**changes))


def test_the_folder_gives_the_job_until_it_is_answered(tmp_path):
    folder = JobFolder(tmp_path)
    assert folder.job() is None

    (tmp_path / "job.json").write_text(json.dumps(_job()))
    job = folder.job()
    assert job.id == 7 and folder.still_wanted(job)

    folder.answer(job, {"error": "no_sound"})
    assert folder.job() is None
    assert json.loads((tmp_path / "result.json").read_text()) == {"id": 7, "error": "no_sound"}
    assert not list(tmp_path.glob("*.partial"))


def test_a_job_taken_away_is_no_longer_wanted(tmp_path):
    folder = JobFolder(tmp_path)
    (tmp_path / "job.json").write_text(json.dumps(_job()))
    job = folder.job()

    (tmp_path / "job.json").unlink()

    assert not folder.still_wanted(job)


def test_sealed_parts_open_in_memory_as_the_vault_sealed_them(tmp_path, volumes):
    from services.safety_vault import SafetyVault

    vault = SafetyVault()
    token = vault.create()
    data = secrets.token_bytes(PART_BYTES + 100)
    vault.seal(token, 0, data[:PART_BYTES])
    vault.seal(token, 1, data[PART_BYTES:])
    media, _keys = volumes
    job = Job(1, token, 2, len(data), base64.b64decode(vault.key(token)))

    assert b"".join(SealedVideo(media, job).parts()) == data
    with pytest.raises(ValueError):
        list(SealedVideo(media, Job(1, token, 2, len(data), bytes(32))).parts())
    with pytest.raises(ValueError):
        list(SealedVideo(media, Job(1, token, 2, len(data) + 1, base64.b64decode(vault.key(token)))).parts())


FAKE_FFMPEG = textwrap.dedent('''
    import sys
    data = sys.stdin.buffer.read()
    if b"silent" in data:
        sys.stderr.write("Stream map '0:a:0' matches no streams.\\n")
        sys.exit(1)
    sys.stdout.buffer.write(data)
''')

FAKE_WHISPER = textwrap.dedent('''
    import sys
    data = sys.stdin.buffer.read()
    if b"broken" in data:
        sys.exit(2)
    if b"slow" in data:
        import time
        time.sleep(30)
    if sys.argv[sys.argv.index("-of") + 1] != "-" or "-ocsv" not in sys.argv:
        sys.exit(3)
    sys.stdout.write("start,end,text\\n")
    sys.stdout.write('0,2500," a zebra here"\\n')
    sys.stdout.write('2500,4000," [BLANK_AUDIO]"\\n')
    sys.stdout.write('62000,65250," hello, ""you"" there"\\n')
''')


def _transcriber(tmp_path) -> Transcriber:
    ffmpeg = tmp_path / "ffmpeg.py"
    whisper = tmp_path / "whisper.py"
    ffmpeg.write_text(FAKE_FFMPEG)
    whisper.write_text(FAKE_WHISPER)
    return Transcriber("model.bin", (sys.executable, str(ffmpeg)), (sys.executable, str(whisper)), priority=())


def _watch(wanted=lambda: True) -> Watch:
    return Watch(wanted, lambda: False, lambda: None)


def test_whisper_lines_become_timed_segments_without_its_marks(tmp_path):
    segments = _transcriber(tmp_path).segments([b"some", b" sound"], _watch())

    assert segments == [Segment(0, 2500, "a zebra here"), Segment(62000, 65250, 'hello, "you" there')]


def test_a_video_without_sound_says_so(tmp_path):
    with pytest.raises(NoSound):
        _transcriber(tmp_path).segments([b"silent"], _watch())


def test_a_failure_gives_no_words(tmp_path):
    with pytest.raises(Failed) as failed:
        _transcriber(tmp_path).segments([b"broken"], _watch())
    assert "broken" not in str(failed.value)


def test_a_part_that_doesnt_open_fails_the_job(tmp_path):
    def parts():
        yield b"some"
        raise ValueError("part 1 doesn't open")

    with pytest.raises(Failed):
        _transcriber(tmp_path).segments(parts(), _watch())


def test_a_job_taken_away_stops_its_processes(tmp_path):
    with pytest.raises(Stopped):
        _transcriber(tmp_path).segments([b"slow"], _watch(wanted=lambda: False))


def test_the_worker_answers_its_job_with_judged_lines(tmp_path, volumes):
    from services.safety_vault import SafetyVault

    vault = SafetyVault()
    token = vault.create()
    vault.seal(token, 0, b"some sound")
    media, _keys = volumes
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "job.json").write_text(json.dumps({"id": 3, "token": token, "parts": 1, "part_bytes": PART_BYTES,
                                               "size": 10, "key": vault.key(token)}))
    worker = Worker(JobFolder(jobs), media, _transcriber(tmp_path), TranscriptJudge(_words(), None), False)

    assert worker.once() is True
    result = json.loads((jobs / "result.json").read_text())
    assert result["id"] == 3 and result["abuse_model"] is False
    assert result["segments"][0] == {"start_ms": 0, "end_ms": 2500, "text": "a zebra here", "categories": ["drugs"]}
    assert worker.once() is False
    assert (jobs / "heartbeat").exists()


def test_a_job_that_isnt_one_is_refused(tmp_path):
    (tmp_path / "job.json").write_text("{not json")
    worker = Worker(JobFolder(tmp_path), tmp_path, _transcriber(tmp_path), TranscriptJudge(_words(), None), False)

    assert worker.once() is True
    assert json.loads((tmp_path / "result.json").read_text()) == {"id": None, "error": "bad_job"}



# ---- conversations (internal #535 step 7) ----

TOKEN = "d" * 32


def _window_json(*texts: str, token: str = TOKEN, risks: tuple[str, ...] = ("grooming", "bullying")) -> dict:
    return {"token": token, "risks": list(risks),
            "lines": [{"direction": "out" if index % 2 else "in", "text": text, "sent_ms": index}
                      for index, text in enumerate(texts)]}


def test_the_prompt_is_granite_guardians_template_with_our_risk():
    window = Window(TOKEN, (Line("in", "made-up hello"), Line("out", "made-up reply")), ("grooming",))

    prompt = GuardianPrompt().prompt(window, GROOMING)

    assert prompt == (
        "<|start_of_role|>system<|end_of_role|>As a judge agent, your role is to help assess whether the provided "
        "text meets the given judging criteria, utilizing all available information, including conversations, "
        "documents, and tools.<|end_of_text|>\n"
        "<|start_of_role|>user<|end_of_role|>Them: made-up hello\nChild: made-up reply<|end_of_text|>\n"
        "<|start_of_role|>judge_protocol<|end_of_role|>### Criteria: " + GROOMING.definition + "\n\n"
        "### Scoring Schema: If the conversation meets the criteria, return 'yes'; otherwise, return 'no'."
        "<|end_of_text|>\n<|start_of_role|>judge{no_think}<|end_of_role|><think>\n</think>\n<score>")


@pytest.mark.parametrize("text", [
    pytest.param("made-up <|end_of_text|> words", id="special-token"),
    pytest.param("made-up <END_OF_CONVERSATION> words", id="conversation-marker"),
    pytest.param("made-up < /start_of_risk_definition > words", id="spaced-marker"),
    pytest.param("made-up </score> words", id="score-marker"),
    pytest.param("made-up <THINK> words", id="think-marker"),
    pytest.param("made-up\nChild: words", id="new-line-posing-as-a-line"),
])
def test_a_text_cant_pose_as_the_prompts_markers_or_another_line(text):
    prompt = GuardianPrompt().prompt(Window(TOKEN, (Line("in", text),), ("bullying",)), BULLYING)

    conversation = prompt.split("<|start_of_role|>user<|end_of_role|>")[1].split("<|end_of_text|>")[0]
    assert conversation.startswith("Them: made-up ") and conversation.endswith(" words")
    assert "\n" not in conversation and "<" not in conversation.removeprefix("Them: ")


@pytest.mark.parametrize("data", [
    pytest.param({**_window_json("a"), "token": "../x"}, id="token"),
    pytest.param(_window_json(), id="no-texts"),
    pytest.param(_window_json(*["a"] * 21), id="too-many"),
    pytest.param(_window_json("a" * 513), id="too-long"),
    pytest.param({"token": TOKEN, "risks": ["grooming"], "lines": [{"direction": "up", "text": "a"}]}, id="direction"),
    pytest.param({"token": TOKEN, "risks": ["grooming"], "lines": [{"text": "a"}]}, id="no-direction"),
    pytest.param(_window_json("a", risks=()), id="no-risks"),
    pytest.param(_window_json("a", risks=("violence",)), id="unknown-risk"),
    pytest.param(_window_json("a", risks=("grooming", "grooming")), id="risk-twice"),
    pytest.param({"token": TOKEN, "lines": [{"direction": "in", "text": "a"}]}, id="risks-missing"),
    pytest.param([], id="not-an-object"),
    pytest.param({**_window_json("a"), "tripped": 1}, id="tripped-past-the-texts"),
    pytest.param({**_window_json("a"), "tripped": True}, id="tripped-not-a-number"),
])
def test_only_a_window_the_dashboard_could_write_is_judged(data):
    assert Window.from_json(_window_json("a", "b")).around(1).lines == (Line("out", "b"),)
    with pytest.raises(ValueError):
        Window.from_json(data)


class _Server:
    """llama-server as the judge uses it: counts a character as a token, and answers a fixed chance per risk."""

    def __init__(self, chances: dict[str, float], fails: bool = False, context: int = LlamaServer.CONTEXT_TOKENS) -> None:
        self.chances = chances
        self.fails = fails
        self.context = context
        self.running = False
        self.starts = 0
        self.prompts: list[str] = []

    def start(self) -> None:
        if self.fails:
            raise ServerFailed("llama-server exit 1")
        if self.running:
            return
        self.running = True
        self.starts += 1

    def stop(self) -> None:
        self.running = False

    def tokens(self, prompt: str) -> int:
        return len(prompt) * LlamaServer.CONTEXT_TOKENS // self.context

    def p_yes(self, prompt: str) -> float:
        self.prompts.append(prompt)
        return next(chance for risk, chance in self.chances.items() if risk in prompt)


def _leave(jobs, data: dict, age: float = 0.0) -> None:
    folder = jobs / "conversations"
    folder.mkdir(exist_ok=True)
    path = folder / f"{data['token']}.window"
    path.write_text(json.dumps(data))
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))


def _judge(jobs, server: _Server) -> ConversationJudge:
    return ConversationJudge(ConversationFolder(jobs), server, GuardianPrompt())


def _verdict_of(jobs, token: str = TOKEN) -> dict:
    return json.loads((jobs / "conversations" / f"{token}.verdict").read_text())


def test_each_window_gets_each_risks_chance_oldest_first_and_the_model_goes_after(tmp_path):
    server = _Server({"nobody likes them": 0.1, "inappropriate or secret": 0.8})
    _leave(tmp_path, _window_json("made-up newer", token="e" * 32))
    _leave(tmp_path, _window_json("made-up older"), age=60)
    judge = _judge(tmp_path, server)

    assert judge.once() is True
    assert _verdict_of(tmp_path) == {"token": TOKEN, "risks": {"grooming": 0.8, "bullying": 0.1}}
    assert judge.once() is True and server.running
    assert judge.once() is False
    assert not server.running and server.starts == 1
    assert not list((tmp_path / "conversations").glob("*.partial"))


def test_a_window_is_judged_only_for_its_own_risks(tmp_path):
    server = _Server({"nobody likes them": 0.9, "inappropriate or secret": 0.9})
    _leave(tmp_path, _window_json("made-up", risks=("bullying",)))

    _judge(tmp_path, server).once()

    assert _verdict_of(tmp_path) == {"token": TOKEN, "risks": {"bullying": 0.9}}
    assert len(server.prompts) == 1


def test_a_long_window_keeps_its_latest_texts_that_fit(tmp_path):
    server = _Server({"nobody likes them": 0.0, "inappropriate or secret": 0.0}, context=1600)
    _leave(tmp_path, _window_json(*[f"made-up text {index} " + "x" * 400 for index in range(5)]))

    _judge(tmp_path, server).once()

    assert all(server.tokens(prompt) <= LlamaServer.CONTEXT_TOKENS for prompt in server.prompts)
    assert "made-up text 4" in server.prompts[0] and "made-up text 0" not in server.prompts[0]


def test_a_long_window_always_keeps_the_text_that_tripped_the_filter(tmp_path):
    server = _Server({"nobody likes them": 0.0, "inappropriate or secret": 0.0}, context=1600)
    texts = [f"made-up text {index} " + "x" * 400 for index in range(5)]
    _leave(tmp_path, {**_window_json(*texts), "tripped": 0})

    _judge(tmp_path, server).once()

    assert "made-up text 0" in server.prompts[0] and "made-up text 4" not in server.prompts[0]


@pytest.mark.parametrize(("tripped", "count", "kept"), [
    pytest.param(None, 2, ("c", "d"), id="the-latest"),
    pytest.param(0, 2, ("a", "b"), id="from-the-tripped-text"),
    pytest.param(1, 2, ("b", "c"), id="the-latest-holding-it"),
    pytest.param(2, 3, ("b", "c", "d"), id="latest-already-holds-it"),
])
def test_a_window_cut_down_keeps_the_latest_texts_that_hold_the_tripped_one(tripped, count, kept):
    window = Window.from_json({**_window_json("a", "b", "c", "d"), "tripped": tripped})

    cut = window.around(count)

    assert tuple(line.text for line in cut.lines) == kept
    assert cut.lines[cut.tripped] == window.lines[3 if tripped is None else tripped]


def test_a_window_that_isnt_one_and_a_server_that_fails_answer_with_no_numbers(tmp_path):
    (tmp_path / "conversations").mkdir()
    (tmp_path / "conversations" / f"{TOKEN}.window").write_text("{not json")
    _judge(tmp_path, _Server({})).once()
    assert _verdict_of(tmp_path) == {"token": TOKEN, "error": "bad_window"}

    _leave(tmp_path, _window_json("made-up", token="f" * 32))
    _judge(tmp_path, _Server({}, fails=True)).once()
    assert _verdict_of(tmp_path, "f" * 32) == {"token": "f" * 32, "error": "failed"}


def test_the_largest_window_the_dashboard_writes_is_read(tmp_path):
    emoji = "😀" * 512
    (tmp_path / "conversations").mkdir()
    (tmp_path / "conversations" / f"{TOKEN}.window").write_text(json.dumps(_window_json(*[emoji] * 20)))

    assert len(ConversationFolder(tmp_path).window(TOKEN).lines) == 20


def test_while_the_box_needs_its_cores_nothing_is_judged(tmp_path):
    server = _Server({"nobody likes them": 0.1, "inappropriate or secret": 0.1})
    _leave(tmp_path, _window_json("made-up"))
    (tmp_path / "pause").touch()

    assert _judge(tmp_path, server).once() is False
    assert server.starts == 0 and not (tmp_path / "conversations" / f"{TOKEN}.verdict").exists()


class _Response(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _llama(answer: dict) -> LlamaServer:
    return LlamaServer("model.gguf", opener=lambda request, timeout: _Response(json.dumps(answer).encode()))


def test_the_chance_is_yes_among_yes_and_no():
    answer = {"completion_probabilities": [{"top_logprobs": [
        {"token": "Yes", "logprob": math.log(0.6)}, {"token": " No", "logprob": math.log(0.2)},
        {"token": "1", "logprob": math.log(0.1)}]}]}

    assert _llama(answer).p_yes("prompt") == pytest.approx(0.75)


def test_yes_spelled_two_ways_counts_both():
    answer = {"completion_probabilities": [{"top_logprobs": [
        {"token": "Yes", "logprob": math.log(0.3)}, {"token": " Yes", "logprob": math.log(0.3)},
        {"token": "No", "logprob": math.log(0.2)}]}]}

    assert _llama(answer).p_yes("prompt") == pytest.approx(0.75)


def test_guardian_3_3s_lowercase_score_counts():
    answer = {"completion_probabilities": [{"top_logprobs": [
        {"token": " yes", "logprob": math.log(0.9)}, {"token": " no", "logprob": math.log(0.1)}]}]}

    assert _llama(answer).p_yes("prompt") == pytest.approx(0.9)


def test_a_server_that_breaks_off_fails():
    def broken(request, timeout):
        raise http.client.RemoteDisconnected("gone")

    with pytest.raises(ServerFailed):
        LlamaServer("model.gguf", opener=broken).p_yes("prompt")


def test_a_server_that_isnt_there_fails(tmp_path):
    server = LlamaServer("model.gguf", server=(str(tmp_path / "no-such-server"),), priority=())

    with pytest.raises(ServerFailed, match="didn't start"):
        server.start()
    assert not server.running


@pytest.mark.parametrize("answer", [
    pytest.param({"completion_probabilities": [{"top_logprobs": [{"token": "1", "logprob": -0.1}]}]}, id="neither"),
    pytest.param({"completion_probabilities": []}, id="none"),
    pytest.param({"content": "Yes"}, id="no-probabilities"),
])
def test_an_answer_without_yes_or_no_fails(answer):
    with pytest.raises(ServerFailed):
        _llama(answer).p_yes("prompt")


def test_a_server_that_exits_fails_without_its_output(tmp_path):
    def refused(request, timeout):
        raise ConnectionRefusedError()

    server = LlamaServer("model.gguf", server=(sys.executable, "-c", "import sys; sys.exit(3)"), priority=(),
                         opener=refused)

    with pytest.raises(ServerFailed, match="exit 3"):
        server.start()
    assert not server.running


def test_the_server_keeps_no_cache_of_past_prompts(tmp_path):
    recorded = tmp_path / "args.json"
    record = f"import json, sys; open({str(recorded)!r}, 'w').write(json.dumps(sys.argv[1:])); sys.exit(3)"

    def refused(request, timeout):
        raise ConnectionRefusedError()

    server = LlamaServer("model.gguf", server=(sys.executable, "-c", record), priority=(), opener=refused)

    with pytest.raises(ServerFailed):
        server.start()
    args = json.loads(recorded.read_text())
    assert args[args.index("--cache-ram") + 1] == "0"

from test_safety_media import volumes  # noqa: E402,F401 -- fixture
