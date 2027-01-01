package org.optigate.app.core

import java.io.IOException
import org.json.JSONException

/** The sealed photos waiting on the phone. */
interface PhotoSource {

    /** The oldest whose alert the box holds; null when there is none, or scanning is off. */
    fun next(): QueuedPhoto?

    /** One part; null when it can't be opened any more. */
    fun part(photo: QueuedPhoto, index: Int): ByteArray?

    /** Sent, or never to be sent: the phone's copy is destroyed. */
    fun done(photo: QueuedPhoto)
}

/** The box's half of sending a photo. */
interface PhotoBox {

    fun announce(photo: QueuedPhoto): UploadProgress

    fun send(photo: QueuedPhoto, index: Int, part: ByteArray): UploadProgress
}

/**
 * Sends the sealed photos (internal #534, design note 4.7), one request at a
 * time, each its own task (`later`), so a check-in never waits behind a
 * photo. The box says which part comes next, so one cut off resumes. A
 * photo the box refuses for good is destroyed; its alert stays text only.
 * Anything else is tried again after a pause that doubles; a check-in,
 * which just reached the box, ends the pause.
 *
 * Not thread-safe: the phone's work thread only.
 */
class PhotoUploader(
    private val photos: PhotoSource,
    private val box: PhotoBox,
    private val later: (Long, () -> Unit) -> Unit,
    private val log: (String, Throwable?) -> Unit,
) {

    private var wanted = false

    /** Only the task queued last acts. */
    private var turn = 0

    private var progress: UploadProgress? = null

    private var pauseMs = FIRST_PAUSE_MS

    /** At every check-in while scanning is on, once its alerts were sent. */
    fun keep() {
        wanted = true
        queue(NOW)
    }

    /** Scanning is off: nothing more is sent. */
    fun stop() {
        wanted = false
        progress = null
    }

    private fun queue(delayMs: Long) {
        turn += 1

        val mine = turn

        later(delayMs) {
            if (mine == turn) {
                step()
            }
        }
    }

    private fun step() {
        if (!wanted) {
            return
        }

        try {
            val photo = photos.next() ?: return

            if (advance(photo)) {
                pauseMs = FIRST_PAUSE_MS
                queue(NOW)
            }
        } catch (e: IOException) {
            retry("interrupted (${e.javaClass.simpleName})", null)
        } catch (e: JSONException) {
            retry("the box's answer couldn't be read", null)
        } catch (e: RuntimeException) {
            retry("step failed", e)
        }
    }

    /** One request; false when the next one waits for its pause, or for good. */
    private fun advance(photo: QueuedPhoto): Boolean {
        try {
            val standing = progress?.takeIf { it.of(photo) }

            val now = if (standing == null) box.announce(photo) else send(photo, standing) ?: return finish(photo, "unreadable")

            progress = now

            return if (now.stored) finish(photo, "sent") else true
        } catch (e: BoxError) {
            progress = null
            return refused(photo, e)
        }
    }

    private fun send(photo: QueuedPhoto, standing: UploadProgress): UploadProgress? {
        val part = photos.part(photo, standing.next) ?: return null

        return box.send(photo, standing.next, part)
    }

    private fun refused(photo: QueuedPhoto, error: BoxError): Boolean =
        when {
            error.code == NOT_SCANNING -> {
                stop()
                false
            }

            error.status == BAD_REQUEST || error.code in FOR_GOOD -> finish(photo, error.code)

            else -> {
                retry(error.code, null)
                false
            }
        }

    private fun finish(photo: QueuedPhoto, why: String): Boolean {
        progress = null
        photos.done(photo)
        log("$TAG: $why", null)

        return true
    }

    private fun retry(why: String, failure: Throwable?) {
        progress = null
        log("$TAG: $why", failure)
        queue(pauseMs)
        pauseMs = minOf(pauseMs * BACKOFF, MAX_PAUSE_MS)
    }

    private companion object {
        const val TAG = "safety photo"
        const val NOW = 0L
        const val FIRST_PAUSE_MS = 60_000L
        const val MAX_PAUSE_MS = 15L * 60L * 1000L
        const val BACKOFF = 2
        const val BAD_REQUEST = 400
        const val NOT_SCANNING = "managed.safety.not_scanning"

        /** The box has it, won't have it, or has begun another for that alert. */
        val FOR_GOOD = setOf("managed.safety.media_received", "managed.safety.no_media_wanted", "managed.safety.media_differs")
    }
}
