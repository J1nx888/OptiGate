package org.optigate.app.device

import android.graphics.Bitmap
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.UUID
import org.optigate.app.core.FoundItem
import org.optigate.app.core.JpegStripper
import org.optigate.app.core.Mp4Stripper
import org.optigate.app.core.NotPlain
import org.optigate.app.core.OutgoingPhoto
import org.optigate.app.core.OutgoingVideo
import org.optigate.app.core.PlainPhoto
import org.optigate.app.core.QueuedPhoto
import org.optigate.app.core.Verdict
import org.optigate.app.core.VideoFacts

/**
 * A flagged video made ready to send (internal #534 step 4c, design note 13): a
 * plain MP4, MOV or 3GP stripped of its metadata and sealed into the queue
 * as it's read, never held whole; one larger than the box takes sends only
 * the frame that flagged it, decoded again and saved as a new JPEG, so it
 * carries nothing else. Then the file's keyed hash is taken again: one
 * that changed since its check sends nothing, and its alert says so. A
 * file that isn't plain sends nothing; its alert stays text only.
 */
class VideoSender(private val files: VideoFiles, private val hash: ContentHash, private val queue: PhotoQueue) {

    fun prepare(item: FoundItem, checked: VideoScanner.Result.Checked): SentVideo {
        val id = UUID.randomUUID().toString()
        val verdict = checked.verdict.verdict

        if (!checked.verdict.sendable || verdict !is Verdict.OtherFlag) {
            return SentVideo(id, verdict, null)
        }

        val sealed = try {
            seal(item, id, verdict)
        } catch (e: IOException) {
            null
        } catch (e: SecurityException) {
            null
        }

        if (sealed != null && !unchanged(item, checked.contentHash)) {
            queue.discard(sealed.queued)
            return SentVideo(id, facts(verdict) { it.copy(fileChanged = true) }, null)
        }

        return SentVideo(id, if (sealed?.frameOnly == true) facts(verdict) { it.copy(frameOnly = true) } else verdict, sealed?.queued)
    }

    private fun seal(item: FoundItem, id: String, verdict: Verdict.OtherFlag): Sealed? =
        files.open(item).use { file ->
            val stripped = try {
                Mp4Stripper(file).strip()
            } catch (e: NotPlain) {
                return null
            }

            if (stripped.size > QueuedPhoto.MAX_VIDEO_BYTES) {
                frame(item, id, verdict)?.let { Sealed(it, frameOnly = true) }
            } else {
                queue.sealVideo(id, OutgoingVideo(verdict)) { out -> stripped.write(file, PIECE_BYTES, out) }?.let { Sealed(it, frameOnly = false) }
            }
        }

    /** The first frame that flagged it, as a new photo. */
    private fun frame(item: FoundItem, id: String, verdict: Verdict.OtherFlag): QueuedPhoto? {
        val atMs = verdict.record.video?.flaggedAtMs?.firstOrNull() ?: return null
        val photo = FlaggedFrame(files).at(item, atMs) ?: return null

        return queue.seal(id, OutgoingPhoto(verdict, photo))
    }

    private fun unchanged(item: FoundItem, contentHash: String): Boolean =
        try {
            files.stream(item).use { hash.of(it) } == contentHash
        } catch (e: IOException) {
            false
        } catch (e: SecurityException) {
            false
        }

    private fun facts(verdict: Verdict.OtherFlag, change: (VideoFacts) -> VideoFacts): Verdict.OtherFlag =
        Verdict.OtherFlag(verdict.record.copy(video = verdict.record.video?.let(change)), verdict.media)

    private class Sealed(val queued: QueuedPhoto, val frameOnly: Boolean)

    private companion object {
        /** Read and sealed a megabyte at a time. */
        const val PIECE_BYTES = 1024 * 1024
    }
}

/** What a checked video raises: its alert's id and verdict, and what was sealed to send with it, if anything. */
class SentVideo(val id: String, val verdict: Verdict, val queued: QueuedPhoto?)

/**
 * One frame of a video, decoded again at its time and saved as a JPEG
 * (step 4c): a new file, so it carries no metadata, upright, at most
 * 2048 px on its long side.
 */
class FlaggedFrame(private val files: VideoFiles) {

    fun at(item: FoundItem, atMs: Long): PlainPhoto? {
        val decoder = VideoDecoder.open { files.source(item, it) } ?: return null
        var picture: Bitmap? = null

        return decoder.use {
            try {
                it.frames(atMs * US_PER_MS - 1) { frame, _ ->
                    picture = frame.bitmap(LONGEST)
                    false
                }

                picture?.let { bitmap -> jpeg(bitmap) }
            } catch (e: IllegalStateException) {
                null
            } finally {
                picture?.recycle()
            }
        }
    }

    private fun jpeg(bitmap: Bitmap): PlainPhoto? {
        val out = ByteArrayOutputStream()

        if (!bitmap.compress(Bitmap.CompressFormat.JPEG, QUALITY, out)) {
            return null
        }

        return try {
            JpegStripper(out.toByteArray()).strip()
        } catch (e: NotPlain) {
            null
        }
    }

    private companion object {
        const val US_PER_MS = 1_000L
        const val LONGEST = 2048
        const val QUALITY = 90
    }
}
