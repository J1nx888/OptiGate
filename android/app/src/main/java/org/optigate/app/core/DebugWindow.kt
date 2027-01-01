package org.optigate.app.core

/**
 * The hour a parent opened USB debugging for (internal #549). `boxEndMs` is the
 * end the box sent; `endMs` is the one the phone keeps, pinned when it
 * first heard of this window: never later than an hour after that. The
 * record outlives its end while the box still sends the same value, so a
 * stuck or repeated value, or a box clock ahead of the phone's, can't open
 * it again. A box that sends a new value at every check-in is not held to
 * an hour; it can push app updates anyway.
 */
class DebugWindow(val boxEndMs: Long, val endMs: Long) {

    init {
        require(endMs in 1..boxEndMs) { "the window must end, and not after the box's end" }
    }

    fun openAt(nowMs: Long): Boolean = nowMs < endMs

    companion object {
        const val LONGEST_MS = 60 * 60 * 1000L

        /**
         * The window to keep after a check-in: none once the box sends none,
         * the known one (open or ended) while it sends the same end, and a
         * new one only for an end still ahead.
         */
        fun next(known: DebugWindow?, boxEndMs: Long?, nowMs: Long): DebugWindow? =
            when {
                boxEndMs == null -> null
                known != null && known.boxEndMs == boxEndMs -> known
                boxEndMs <= nowMs -> null
                else -> DebugWindow(boxEndMs, minOf(boxEndMs, nowMs + LONGEST_MS))
            }
    }
}
