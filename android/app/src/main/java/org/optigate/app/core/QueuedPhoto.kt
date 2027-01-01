package org.optigate.app.core

import org.json.JSONObject

/**
 * A sealed photo waiting to be sent (internal #534, design note 4.7), or a
 * flagged video (step 4c): its alert's id, and what the box is told before
 * it. A video turns itself, so it goes upright.
 */
class QueuedPhoto(
    val id: String,
    val sizeBytes: Int,
    val sha256: String,
    val orientation: PhotoOrientation,
    val queuedMs: Long,
    val video: Boolean = false,
) {

    init {
        val most = if (video) MAX_VIDEO_BYTES else PlainPhoto.MAX_BYTES

        require(id.isNotEmpty() && sha256.isNotEmpty()) { "a queued file names its alert and content" }
        require(sizeBytes in 1..most) { "a queued file of 1 to $most bytes" }
        require(!video || orientation == PhotoOrientation.UPRIGHT) { "a video goes upright" }
    }

    val parts: Int = (sizeBytes + PART_BYTES - 1) / PART_BYTES

    fun part(index: Int): IntRange {
        require(index in 0 until parts) { "part $index of $parts" }

        return index * PART_BYTES until minOf((index + 1) * PART_BYTES, sizeBytes)
    }

    fun announcement(): ByteArray =
        JSONObject()
            .put("size_bytes", sizeBytes)
            .put("sha256", sha256)
            .put("rotation", orientation.exif)
            .also { if (video) it.put("video", true) }
            .toString()
            .toByteArray()

    companion object {
        /** The box takes a photo in parts of this size, small enough to never reach its disk unencrypted. */
        const val PART_BYTES = 256 * 1024

        /** A photo not sent by then is deleted, and its expiry is an alert. */
        const val KEPT_MS = 72L * 60L * 60L * 1000L

        /** The box takes no larger video; a larger one sends the frame that flagged it. */
        const val MAX_VIDEO_BYTES = 500 * 1024 * 1024

        /** Further photos wait for no room: their alerts stay text only. */
        const val MAX_QUEUED_BYTES = 256L * 1024L * 1024L

        fun of(id: String, photo: PlainPhoto, nowMs: Long): QueuedPhoto =
            QueuedPhoto(id, photo.bytes.size, Sha256(photo.bytes).toString(), photo.orientation, nowMs)
    }
}

/** How much of a photo the box has: the part it wants next, or all of it. */
class UploadProgress(private val photo: QueuedPhoto, answer: JSONObject) {

    val next: Int = answer.getInt("next")

    val stored: Boolean = answer.getBoolean("stored")

    init {
        require(answer.getInt("part_bytes") == QueuedPhoto.PART_BYTES && answer.getInt("parts") == photo.parts) {
            "the box cuts photos differently"
        }
        require(next in 0..photo.parts && stored == (next == photo.parts)) { "part $next of ${photo.parts}" }
    }

    fun of(other: QueuedPhoto): Boolean = photo.id == other.id
}
