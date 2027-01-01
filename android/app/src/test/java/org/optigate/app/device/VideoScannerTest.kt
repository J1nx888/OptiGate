package org.optigate.app.device

import ai.onnxruntime.OrtException
import android.graphics.Bitmap
import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.CautionLevel
import org.optigate.app.core.FoundItem
import org.optigate.app.core.NudityScores
import org.optigate.app.core.PictureWords
import org.optigate.app.core.ScannedPhoto
import org.optigate.app.core.Verdict
import org.optigate.app.core.VerdictRule
import org.optigate.app.device.VideoScanner.Result

/** How a video's check ends when its file or the phone's decoder fails (internal #534 step 4b, internal #817). */
class VideoScannerTest {

    private val item = FoundItem("video:7", FoundItem.Source.INDEX, 1_000L, "VID_1.mp4", 50_000_000L, "video/mp4", "DCIM/Camera/", "com.camera")

    /** No test here decodes a frame, so no model is asked. */
    private object NoModels : PictureModels {
        override fun nudity(view: Bitmap): NudityScores = throw AssertionError()
        override fun scenes(view: Bitmap): Map<String, Float> = throw AssertionError()
        override fun words(picture: Bitmap): PictureWords? = throw AssertionError()
        override fun closely(first: Verdict.OtherFlag, photo: ScannedPhoto, whole: Bitmap, picture: Bitmap): Verdict? = throw AssertionError()
    }

    /** A track whose decoding ends as `decode` says, with no frame shown. */
    private class Track(private val decode: () -> Boolean) : VideoFrames {
        override val durationUs = 5_000_000L
        override val width = 1_920
        override val height = 1_080
        var closed = false

        override fun frames(afterUs: Long, each: (DecodedFrame, Boolean) -> Boolean): Boolean = decode()

        override fun close() {
            closed = true
        }
    }

    private fun scan(hash: (FoundItem) -> String = { HASH }, open: (FoundItem) -> VideoFrames?): Result =
        VideoScanner(hash, open, VerdictRule(CautionLevel.DEFAULT, VerdictRule.SCENE_THRESHOLD), { false }, NoModels)
            .scan(item, null, { { true } }) {}

    @Test
    fun aModelThatFailsOnAFrameLeavesTheVideoWaiting() {
        val track = Track { ModelFailed.unlessItRuns { throw OrtException("out of memory") } }

        assertEquals(Result.Missing, scan { track })
        assertTrue(track.closed)
    }

    @Test
    fun aDecoderThatFailsOnTheVideoItselfMakesItUnreadable() {
        assertEquals(Result.Unreadable, scan { Track { throw IllegalStateException("broken stream") } })
    }

    @Test
    fun aDecoderAnotherAppTookLeavesTheVideoWaiting() {
        val track = Track { throw IOException("another app has the decoder") }

        assertEquals(Result.Missing, scan { track })
        assertTrue(track.closed)
    }

    @Test
    fun aFileThatIsNoVideoIsUnreadableRatherThanWaitingForEver() {
        assertEquals(Result.Unreadable, scan { throw IOException("Failed to instantiate extractor.") })
    }

    @Test
    fun aVideoThatOpensAtTheSecondTryWaits() {
        var tries = 0

        assertEquals(Result.Missing, scan { if (++tries == 1) throw IOException("the media service restarted") else Track { true } })
    }

    @Test
    fun aVideoDeletedOrChangedBeforeItOpensIsLeftToTheNextLook() {
        val hashes = mutableListOf(HASH)
        val deleted = { _: FoundItem -> hashes.removeFirstOrNull() ?: throw IOException("gone") }
        val versions = mutableListOf(HASH, "d".repeat(64))

        assertEquals(Result.Missing, scan(deleted) { throw IOException("gone") })
        assertEquals(Result.Missing, scan({ versions.removeAt(0) }) { throw IOException("being written") })
    }

    @Test
    fun aVideoThatShowedNoFrameIsUnreadableNotClean() {
        assertEquals(Result.Unreadable, scan { Track { true } })
    }

    @Test
    fun aChecksTimeBeginsOnceTheFileWasRead() {
        val steps = mutableListOf<String>()
        val rule = VerdictRule(CautionLevel.DEFAULT, VerdictRule.SCENE_THRESHOLD)
        val scanner = VideoScanner({ steps.add("read"); HASH }, { Track { true } }, rule, { false }, NoModels)

        scanner.scan(item, null, { steps.add("begin"); { true } }) {}

        assertEquals(listOf("read", "begin"), steps)
    }

    private companion object {
        val HASH = "c".repeat(64)
    }
}
