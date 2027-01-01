package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * What a video's checked frames add up to (internal #534 step 4b, design note
 * 13): both nudity models agreeing on FRAMES_TO_AGREE frames puts the whole
 * video on the sexual path: on one alone they are too often wrong
 * (2027-01-01). Otherwise every category any frame was flagged for, the
 * words of those frames together, and when each flagged frame is. A video
 * is held back, its alert text only, when any frame reached Strict on a
 * nudity model, or a frame flagged only for its words wasn't sure enough
 * under 3d's closer look: what could be sent is what was checked, and
 * unsure is not sent. Only what a photo may be sent for is (OutgoingPhoto).
 */
class VideoFindings private constructor(
    private var framesChecked: Int,
    private val flaggedAtMs: MutableList<Long>,
    private val categories: MutableSet<String>,
    private var byPicture: Boolean,
    private val lines: MutableList<String>,
    private val flaggedLines: MutableList<String>,
    private val wordCategories: MutableSet<String>,
    private val agreedAtMs: MutableSet<Long>,
    private var held: Boolean,
) {

    constructor() : this(0, mutableListOf(), mutableSetOf(), false, mutableListOf(), mutableListOf(), mutableSetOf(), mutableSetOf(), false)

    /** Whether any frame was checked: without one, nothing says the video is clean. */
    fun any(): Boolean = framesChecked > 0

    /** One frame the nudity models saw; `strict`: whether it reached Strict on either. */
    fun checked(strict: Boolean) {
        framesChecked += 1
        held = held || strict
    }

    /** A frame, or a part of it, both nudity models called sexual. */
    fun agreed(timeMs: Long) {
        agreedAtMs.add(timeMs)
        held = true
    }

    /** Whether enough frames agree: the rest needn't be checked. */
    fun onSexualPath(): Boolean = agreedAtMs.size >= FRAMES_TO_AGREE

    /** A frame's other-path verdict. */
    fun flagged(timeMs: Long, record: TextRecord) {
        categories.addAll(record.categories)
        byPicture = byPicture || record.flaggedBy == FlaggedBy.PICTURE
        record.words?.let { add(it) }

        if (flaggedAtMs.size < VideoFacts.MAX_FLAGGED_TIMES && timeMs !in flaggedAtMs) {
            flaggedAtMs.add(timeMs)
        }
    }

    /** A frame flagged only for its words, too unsure under the closer look to be sent. */
    fun unsure() {
        held = true
    }

    fun verdict(video: ScannedPhoto, durationMs: Long, rule: VerdictRule): VideoVerdict {
        val words = words()

        if (onSexualPath()) {
            val record = (rule.withWords(rule.sexualPath(video), video, words) as Verdict.SexualPath).record
            val times = (agreedAtMs + flaggedAtMs).take(VideoFacts.MAX_FLAGGED_TIMES).sorted()

            return VideoVerdict(Verdict.SexualPath(record.copy(video = VideoFacts(durationMs, framesChecked, times))), sendable = false)
        }

        if (categories.isEmpty()) {
            return VideoVerdict(Verdict.Clean, sendable = false)
        }

        val sorted = SafetyCategory.sorted(categories)
        val record = video.record(sorted.first(), rule.level).copy(
            categories = sorted,
            flaggedBy = if (byPicture) FlaggedBy.PICTURE else FlaggedBy.WORDS,
            words = words,
            video = VideoFacts(durationMs, framesChecked, flaggedAtMs.toList()),
        )

        val flag = Verdict.OtherFlag(record, MediaRef(video.item.key))

        return VideoVerdict(flag, sendable = !held && OutgoingPhoto.allows(flag))
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put(FRAMES, framesChecked)
            .put(FLAGGED_AT, JSONArray(flaggedAtMs))
            .put(CATEGORIES, JSONArray(categories.toList()))
            .put(BY_PICTURE, byPicture)
            .put(LINES, JSONArray(lines))
            .put(FLAGGED_LINES, JSONArray(flaggedLines))
            .put(WORD_CATEGORIES, JSONArray(wordCategories.toList()))
            .put(AGREED_AT, JSONArray(agreedAtMs.toList()))
            .put(HELD, held)

    /** A line seen in several frames is kept once, and no more than an alert holds. */
    private fun add(words: PictureWords) {
        words.text.lines().filter { it.isNotBlank() && it !in lines }.forEach { lines.add(it) }
        words.flagged.filterNot { it in flaggedLines }.forEach { flaggedLines.add(it) }
        wordCategories.addAll(words.categories)
    }

    private fun words(): PictureWords? {
        if (lines.isEmpty() && flaggedLines.isEmpty()) {
            return null
        }

        val flagged = flaggedLines.take(PictureWords.MAX_FLAGGED)

        return PictureWords(lines.joinToString(LINE_BREAK).take(PictureWords.MAX_TEXT), flagged, if (flagged.isEmpty()) emptySet() else wordCategories)
    }

    companion object {
        /** No ordinary video measured had more than one (design note 5, 2027-01-01). */
        const val FRAMES_TO_AGREE = 2

        private const val FRAMES = "frames"
        private const val FLAGGED_AT = "flagged_at_ms"
        private const val CATEGORIES = "categories"
        private const val BY_PICTURE = "by_picture"
        private const val LINES = "lines"
        private const val FLAGGED_LINES = "flagged_lines"
        private const val WORD_CATEGORIES = "word_categories"
        private const val AGREED_AT = "agreed_at_ms"
        private const val HELD = "held"
        private const val LINE_BREAK = "\n"

        /** A check an older version paused knows no frame both models agreed on. */
        fun fromJson(json: JSONObject): VideoFindings =
            VideoFindings(
                json.getInt(FRAMES),
                longs(json.getJSONArray(FLAGGED_AT)),
                strings(json.getJSONArray(CATEGORIES)).toMutableSet(),
                json.getBoolean(BY_PICTURE),
                strings(json.getJSONArray(LINES)),
                strings(json.getJSONArray(FLAGGED_LINES)),
                strings(json.getJSONArray(WORD_CATEGORIES)).toMutableSet(),
                longs(json.optJSONArray(AGREED_AT) ?: JSONArray()).toMutableSet(),
                json.getBoolean(HELD),
            )

        private fun longs(array: JSONArray): MutableList<Long> = (0 until array.length()).mapTo(mutableListOf()) { array.getLong(it) }

        private fun strings(array: JSONArray): MutableList<String> = (0 until array.length()).mapTo(mutableListOf()) { array.getString(it) }
    }
}

/** A video's verdict, and whether the video itself may be sent with its alert (step 4c). */
class VideoVerdict(val verdict: Verdict, val sendable: Boolean) {

    init {
        require(!sendable || verdict is Verdict.OtherFlag) { "only an other-path video is ever sent" }
    }
}

/**
 * A video check cut short (internal #534 step 4b): the file it was of, by its
 * keyed hash, the last frame judged, and what the sampler and the frames
 * so far stand at, so it goes on where it stopped, after a restart too.
 */
class VideoProgress(val contentHash: String, val doneUs: Long, val sampler: SamplerState, private val findings: JSONObject) {

    init {
        require(contentHash.isNotEmpty()) { "progress is of one file" }
    }

    fun findings(): VideoFindings = VideoFindings.fromJson(findings)

    fun toJson(): JSONObject =
        JSONObject()
            .put(HASH, contentHash)
            .put(DONE_US, doneUs)
            .put(SAMPLER, sampler.toJson())
            .put(FINDINGS, findings)

    companion object {
        /** Before its first frame. */
        const val NOTHING_DONE_US = -1L

        private const val HASH = "hash"
        private const val DONE_US = "done_us"
        private const val SAMPLER = "sampler"
        private const val FINDINGS = "findings"

        fun of(contentHash: String, doneUs: Long, sampler: SamplerState, findings: VideoFindings): VideoProgress =
            VideoProgress(contentHash, doneUs, sampler, findings.toJson())

        fun fromJson(json: JSONObject): VideoProgress =
            VideoProgress(json.getString(HASH), json.getLong(DONE_US), SamplerState.fromJson(json.getJSONObject(SAMPLER)), json.getJSONObject(FINDINGS))
    }
}
