package org.optigate.app.core

/**
 * The time each request carries. The box takes a request only when its
 * time is later than the last one it took, so two requests in the same
 * millisecond, or after the clock steps back a little, still go up. It
 * also takes only a time within 5 minutes of its own clock, so once the
 * phone's clock was further ahead and is right again, the wall clock
 * counts alone: the box took none of the requests since (internal #819). It may
 * hold a time up to those 5 minutes ahead, never more.
 */
class RequestClock(
    private val wallClock: () -> Long,
    private var last: Long,
) {

    init {
        require(last >= 0) { "negative time" }
    }

    @Synchronized
    fun next(): Long {
        val now = wallClock()
        last = if (last - now > MAX_AHEAD_MS) now else maxOf(now, last + 1)

        return last
    }

    private companion object {
        /** The box's own limit (managed_devices.SignedRequest.MAX_SKEW_MS). */
        const val MAX_AHEAD_MS = 5L * 60L * 1000L
    }
}
