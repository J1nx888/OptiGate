package org.optigate.app.core

/**
 * What scanning one photo decided (internal #534, design note 4.4). The sexual
 * path can't carry the file: the compiler enforces it, not a setting.
 */
sealed interface Verdict {

    object Clean : Verdict

    /** Possibly sexual, both nudity models agreeing. Holds only text and numbers: never a Uri, a File or bytes. */
    data class SexualPath(val record: TextRecord) : Verdict

    /** Flagged, not sexual: a plain photo of weapons or drugs may be sent (UploadCheck). */
    data class OtherFlag(val record: TextRecord, val media: MediaRef) : Verdict
}

/** A photo's verdict, and whether the photo itself may be sent with its alert: never while a nudity model doubts it. */
class PhotoVerdict(val verdict: Verdict, val sendable: Boolean) {

    init {
        require(!sendable || verdict !is Verdict.SexualPath) { "the sexual path is never sent" }
    }
}

/**
 * What a parent's alert says about a photo: text and numbers only. The
 * confidence is always "possible", never "found". `name` and `folder` let a
 * parent find it on the phone (owner, 2026-11-28).
 */
data class TextRecord(
    val category: String,
    val foundMs: Long,
    val source: String,
    val name: String,
    val folder: String,
    val mimeType: String,
    val sizeBytes: Long,
    val width: Int,
    val height: Int,
    val contentHash: String,
    val level: String,
    val categories: List<String> = listOf(category),
    val flaggedBy: FlaggedBy = FlaggedBy.PICTURE,
    val words: PictureWords? = null,
    val datedMs: Long? = null,
    val video: VideoFacts? = null,
) {

    val confidence: String = POSSIBLE

    init {
        require(category.isNotEmpty() && contentHash.isNotEmpty()) { "a record names its category and file" }
        require(category == categories.firstOrNull()) { "the most serious category is the record's" }
        require(flaggedBy == FlaggedBy.PICTURE || words?.categories?.isNotEmpty() == true) { "words that flagged a picture are in its record" }
        require(sizeBytes > 0 && width > 0 && height > 0) { "a record is of a real photo" }
    }

    private companion object {
        const val POSSIBLE = "possible"
    }
}

/**
 * A video's length, how many of its frames were checked, and when the
 * flagged ones are (internal #534 step 4b); whether only the frame that flagged
 * it is sent, the video being larger than the box takes, and whether the
 * file changed after it was checked, so nothing was sent (step 4c).
 */
data class VideoFacts(
    val durationMs: Long,
    val framesChecked: Int,
    val flaggedAtMs: List<Long>,
    val frameOnly: Boolean = false,
    val fileChanged: Boolean = false,
) {

    init {
        require(durationMs >= 0 && framesChecked >= 0) { "a video's length and frames are counts" }
        require(flaggedAtMs.size <= MAX_FLAGGED_TIMES && flaggedAtMs.all { it >= 0 }) { "at most $MAX_FLAGGED_TIMES times in a video" }
    }

    companion object {
        /** The box takes no more (dashboard/services/safety_findings.py). */
        const val MAX_FLAGGED_TIMES = 20
    }
}

/** Whether a picture was flagged for what it shows, or for nothing but its words. */
enum class FlaggedBy(val key: String) {
    PICTURE("picture"),
    WORDS("words"),
}

/** Which photo an other-path verdict is of: its ledger key, never its bytes. The upload queue never reads it again. */
data class MediaRef(val key: String) {

    init {
        require(key.isNotEmpty()) { "a media reference needs its key" }
    }
}
