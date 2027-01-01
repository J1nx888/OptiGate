package org.optigate.app.device

import android.os.SystemClock
import android.util.Log

/**
 * Keeps the held connection open while the phone is managed (internal #532):
 * one request after another, a check-in whenever the box asks for one, and
 * longer pauses while the box can't be reached. The 5-minute check-in
 * carries everything anyway, so a failure here only makes things slower.
 */
class ChannelLoop(
    private val channel: BoxChannel,
    private val wanted: () -> Boolean,
    private val called: () -> Unit,
    private val failed: () -> Unit,
) {

    @Volatile
    private var running = true

    /** Blocks until stop(), or until the phone is no longer managed. */
    fun run() {
        var pauseMs = FIRST_PAUSE_MS

        while (running && wanted()) {
            val startedMs = SystemClock.elapsedRealtime()

            try {
                if (channel.listen()) {
                    called()
                }

                pauseMs = FIRST_PAUSE_MS
                rest(MIN_ROUND_MS - (SystemClock.elapsedRealtime() - startedMs))
            } catch (e: InterruptedException) {
                return
            } catch (e: Exception) {
                if (!running) {
                    return
                }

                Log.i(TAG, "held connection failed", e)
                failed()
                rest(pauseMs)
                pauseMs = minOf(pauseMs * BACKOFF, MAX_PAUSE_MS)
            }
        }
    }

    fun stop() {
        running = false
    }

    private fun rest(ms: Long) {
        if (ms <= 0) {
            return
        }

        try {
            Thread.sleep(ms)
        } catch (e: InterruptedException) {
            running = false
        }
    }

    private companion object {
        const val TAG = "OptiGate"

        /** A box that answers at once can't make the phone ask again and again. */
        const val MIN_ROUND_MS = 5_000L

        const val FIRST_PAUSE_MS = 15_000L
        const val MAX_PAUSE_MS = 5 * 60 * 1000L
        const val BACKOFF = 2
    }
}
