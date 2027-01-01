package org.optigate.app.core

/**
 * A file downloaded from the box in ranges, so a download resumes where it
 * stopped and every request is short (internal #534, design note 4.9): the phone
 * sends one request at a time, and a check-in must not wait behind a whole
 * model.
 */
class DownloadChunks(private val size: Long, private val chunkBytes: Long) {

    init {
        require(size > 0 && chunkBytes > 0) { "an empty file or chunk" }
    }

    /** The next range to ask for, both ends included; null once `received` is the whole file. */
    fun next(received: Long): LongRange? {
        require(received in 0..size) { "received $received of $size" }

        if (received == size) {
            return null
        }

        return received until minOf(received + chunkBytes, size)
    }
}
