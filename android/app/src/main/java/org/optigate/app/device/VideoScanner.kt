package org.optigate.app.device

import android.graphics.Bitmap
import java.io.IOException
import org.optigate.app.core.CautionLevel
import org.optigate.app.core.FlaggedBy
import org.optigate.app.core.FoundItem
import org.optigate.app.core.FrameSampler
import org.optigate.app.core.Nudity
import org.optigate.app.core.SamplerState
import org.optigate.app.core.ScannedPhoto
import org.optigate.app.core.TextTiles
import org.optigate.app.core.Verdict
import org.optigate.app.core.VerdictRule
import org.optigate.app.core.VideoFindings
import org.optigate.app.core.VideoProgress
import org.optigate.app.core.VideoVerdict

/**
 * Checks found videos (internal #534 step 4b, design note 13): the keyed hash of
 * the whole file first, read a part at a time, so one checked before isn't
 * checked again; then its frames decoded in order, in memory, and those
 * the sampler picks judged through the picture models. Enough frames both
 * nudity models call sexual end the check: the whole video takes the sexual
 * path. One only a single model doubts keeps the video from being sent, and
 * the check goes on (VideoFindings). A check told to stop pauses where it
 * is, and its progress goes on from there, after a restart too, unless the file changed. Nothing is written but that
 * progress: no frame, no copy, no thumbnail.
 */
class VideoScanner(
    private val hash: (FoundItem) -> String,
    private val open: (FoundItem) -> VideoFrames?,
    private val rule: VerdictRule,
    private val known: (String) -> Boolean,
    private val models: PictureModels,
) {

    sealed interface Result {

        class Checked(val contentHash: String, val verdict: VideoVerdict) : Result

        /** Stopped before its end: where it stands. */
        class Paused(val progress: VideoProgress) : Result

        /** Checked before: a copy, or a restore. */
        object Known : Result

        /** Not a video the phone can decode, or one that gave no frame. */
        object Unreadable : Result

        /** Gone, or not readable or checkable now: the next look says which. */
        object Missing : Result
    }

    /**
     * `resumed`: where an earlier check stopped; `begin`: asked once the file
     * was read, for what then says whether the check may go on; `keep`:
     * progress worth saving on the way.
     */
    fun scan(item: FoundItem, resumed: VideoProgress?, begin: () -> () -> Boolean, keep: (VideoProgress) -> Unit): Result {
        val contentHash = hashOf(item) ?: return Result.Missing

        val progress = resumed?.takeIf { it.contentHash == contentHash }

        if (progress == null && known(contentHash)) {
            return Result.Known
        }

        val decoder = try {
            open(item)
        } catch (e: IOException) {
            return if (refusedAgain(item, contentHash)) Result.Unreadable else Result.Missing
        } catch (e: IllegalArgumentException) {
            return Result.Unreadable
        } ?: return Result.Unreadable

        return decoder.use { Check(item, contentHash, it, progress, begin(), keep).run() }
    }

    /** Null when the file is gone, or not readable now. */
    private fun hashOf(item: FoundItem): String? =
        try {
            hash(item)
        } catch (e: IOException) {
            null
        } catch (e: SecurityException) {
            null
        }

    /**
     * Android gives the same IOException for a file that is no video (cut
     * short, or something else under a video's name) as for one just
     * deleted or a passing failure: it's no video when the same file, still
     * there, is refused a second time.
     */
    private fun refusedAgain(item: FoundItem, contentHash: String): Boolean {
        if (hashOf(item) != contentHash) {
            return false
        }

        return try {
            open(item)?.close()
            false
        } catch (e: IOException) {
            true
        }
    }

    /** One video's check, from where it stood. */
    private inner class Check(
        item: FoundItem,
        private val contentHash: String,
        private val decoder: VideoFrames,
        resumed: VideoProgress?,
        private val going: () -> Boolean,
        private val keep: (VideoProgress) -> Unit,
    ) {

        private val video = ScannedPhoto(item, decoder.width, decoder.height, contentHash)

        private val sampler = FrameSampler(resumed?.sampler ?: SamplerState.START)

        private val findings = resumed?.findings() ?: VideoFindings()

        private var doneUs = resumed?.doneUs ?: VideoProgress.NOTHING_DONE_US

        private var savedUs = doneUs

        private var askedUs: Long? = null

        private var sexual = false

        fun run(): Result {
            val ended = try {
                decoder.frames(doneUs, ::judge)
            } catch (e: IOException) {
                return Result.Missing
            } catch (e: IllegalStateException) {
                return Result.Unreadable
            } catch (e: OutOfMemoryError) {
                return Result.Unreadable
            } catch (e: ModelFailed) {
                return Result.Missing
            }

            return when {
                !ended && !sexual -> Result.Paused(progress())
                findings.any() -> Result.Checked(contentHash, findings.verdict(video, durationMs(), rule))
                else -> Result.Unreadable
            }
        }

        /** False to stop: told to, or enough sexual frames decided it. */
        private fun judge(frame: DecodedFrame, last: Boolean): Boolean {
            if (!stillGoing(frame.timeUs)) {
                return false
            }

            val look = sampler.look(frame.timeUs, frame.hash(), last)

            doneUs = frame.timeUs

            if (look != FrameSampler.Look.NONE && !passed(frame, look == FrameSampler.Look.FULL)) {
                sexual = true
                return false
            }

            if (doneUs - savedUs >= SAVE_EVERY_US) {
                savedUs = doneUs
                keep(progress())
            }

            return true
        }

        /** Asked once a second of the video: it checks the phone's power and network. */
        private fun stillGoing(timeUs: Long): Boolean {
            val asked = askedUs

            if (asked != null && timeUs - asked < ASK_EVERY_US) {
                return true
            }

            askedUs = timeUs

            return going()
        }

        /** False once enough frames are sexual. */
        private fun passed(frame: DecodedFrame, full: Boolean): Boolean {
            val timeMs = frame.timeUs / US_PER_MS
            val whole = frame.bitmap(PhotoDecoder.MAX_SIDE)

            try {
                val scores = models.nudity(whole)

                findings.checked(CautionLevel.STRICT.nudity(scores) != Nudity.NONE)

                if (rule.nudity(scores) == Nudity.AGREED) {
                    findings.agreed(timeMs)
                }

                if (!full || findings.onSexualPath()) {
                    return !findings.onSexualPath()
                }

                val words = models.words(frame.bitmap(wordsSide(frame)))
                val verdict = rule.withWords(rule.of(video, models.scenes(whole)), video, words) as? Verdict.OtherFlag ?: return true

                if (verdict.record.flaggedBy == FlaggedBy.WORDS) {
                    when (closely(frame, verdict, whole)) {
                        is Verdict.SexualPath -> findings.agreed(timeMs)
                        null -> findings.unsure()
                        else -> Unit
                    }
                }

                findings.flagged(timeMs, verdict.record)

                return !findings.onSexualPath()
            } finally {
                whole.recycle()
            }
        }

        private fun closely(frame: DecodedFrame, first: Verdict.OtherFlag, whole: Bitmap): Verdict? {
            val picture = frame.bitmap(PhotoDecoder.OWN_DETAIL)

            return try {
                models.closely(first, video, whole, picture)
            } finally {
                picture.recycle()
            }
        }

        private fun wordsSide(frame: DecodedFrame): Int = (maxOf(frame.width, frame.height) * TextTiles.scale(frame.width, frame.height)).toInt()

        /** The track's own length, or as far as it decoded when it doesn't say. */
        private fun durationMs(): Long = maxOf(decoder.durationUs, doneUs, 0L) / US_PER_MS

        private fun progress(): VideoProgress = VideoProgress.of(contentHash, doneUs, sampler.state, findings)
    }

    private companion object {
        const val US_PER_MS = 1_000L
        const val ASK_EVERY_US = 1_000_000L

        /** A cut-off loses at most this much of the video's checking. */
        const val SAVE_EVERY_US = 30_000_000L
    }
}
