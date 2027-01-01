package org.optigate.app.core

/**
 * Decides whether a checked photo may go to the box (internal #534, design note
 * 4.7; owner, 2026-11-28 and 2026-11-30): only one that shows weapons or
 * drugs, or is flagged for its words, only a plain photo no nudity model
 * doubts, and only if, stripped of its metadata and turned upright, that
 * is still so and it is still flagged. Everything else flagged stays a text-only alert.
 */
class UploadCheck {

    class Decision(val verdict: Verdict, val photo: OutgoingPhoto?)

    /** Scores the stripped photo: null when it can't be decoded, is see-through, or isn't sure enough. */
    interface Again {

        fun shown(photo: PlainPhoto): PhotoVerdict?

        /** For one flagged only for its words: the closer look. */
        fun closely(photo: PlainPhoto, first: Verdict.OtherFlag): Verdict?
    }

    /** `bytes`: those the verdict is of. One too large for the phone's memory stays text only. */
    fun of(judged: PhotoVerdict, bytes: ByteArray, again: Again): Decision {
        val verdict = judged.verdict

        if (!judged.sendable || verdict !is Verdict.OtherFlag || !OutgoingPhoto.allows(verdict)) {
            return Decision(verdict, null)
        }

        return try {
            stripped(verdict, bytes, again)
        } catch (e: OutOfMemoryError) {
            Decision(verdict, null)
        }
    }

    private fun stripped(verdict: Verdict.OtherFlag, bytes: ByteArray, again: Again): Decision {
        val plain = strip(bytes) ?: return Decision(verdict, null)

        val second = when (verdict.record.flaggedBy) {
            FlaggedBy.PICTURE -> again.shown(plain)?.let(::sure)
            FlaggedBy.WORDS -> again.closely(plain, verdict)
        }

        return when (second) {
            is Verdict.SexualPath -> Decision(second, null)
            is Verdict.OtherFlag -> Decision(verdict, if (sameWay(verdict, second)) OutgoingPhoto(verdict, plain) else null)
            Verdict.Clean, null -> Decision(verdict, null)
        }
    }

    /** Null for one a nudity model doubts now: it isn't sent. */
    private fun sure(again: PhotoVerdict): Verdict? = again.verdict.takeIf { again.sendable || it is Verdict.SexualPath }

    private fun sameWay(first: Verdict.OtherFlag, second: Verdict.OtherFlag): Boolean =
        second.record.flaggedBy == first.record.flaggedBy && OutgoingPhoto.allows(second)

    private fun strip(bytes: ByteArray): PlainPhoto? {
        if (bytes.size > PlainPhoto.MAX_BYTES) {
            return null
        }

        val walk = ByteWalk(bytes)

        return try {
            when {
                walk.startsWith(JpegStripper.START) -> JpegStripper(bytes).strip()
                walk.startsWith(PngStripper.START) -> PngStripper(bytes).strip()
                else -> null
            }
        } catch (e: NotPlain) {
            null
        }
    }
}

/** A photo for the upload queue. Made only from an other-path verdict: the sexual path has none to give. */
class OutgoingPhoto(val flag: Verdict.OtherFlag, val photo: PlainPhoto) {

    init {
        require(allows(flag)) { "${flag.record.category} is never sent" }
    }

    companion object {
        /** What a picture may show and be sent. The box takes no other category either (dashboard/services/safety_media.py). */
        private val SENT = setOf("weapons", "drugs")

        /** For what it shows, or for nothing but its words, whatever they are flagged for. */
        fun allows(flag: Verdict.OtherFlag): Boolean =
            flag.record.categories.all { it in SafetyCategory.OF_WORDS } && when (flag.record.flaggedBy) {
                FlaggedBy.PICTURE -> flag.record.categories.any { it in SENT }
                FlaggedBy.WORDS -> true
            }
    }
}

/**
 * A whole video for the upload queue (internal #534 step 4e): made only from an
 * other-path verdict of a video that may be sent, the same rule as a photo.
 * One sent as its frame alone goes as an [OutgoingPhoto].
 */
class OutgoingVideo(val flag: Verdict.OtherFlag) {

    init {
        require(OutgoingPhoto.allows(flag)) { "${flag.record.category} is never sent" }
        require(flag.record.video?.let { !it.frameOnly && !it.fileChanged } == true) { "only a checked, unchanged video is sent whole" }
    }
}
