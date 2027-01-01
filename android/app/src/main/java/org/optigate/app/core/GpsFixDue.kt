package org.optigate.app.core

/**
 * When the phone looks for a GPS position while sharing (internal #532). The
 * low-power position (Wi-Fi and cell towers) comes every few minutes; GPS
 * only now and then, so the chip is off most of the time: kept on, it used
 * most of the battery (Test-S23, 2026-11-24). Without cell service and
 * Google's Wi-Fi positioning, these are the only positions there are.
 */
class GpsFixDue(private val intervalMs: Long = INTERVAL_MS) {

    /** `lastTriedMs` 0 is never; a time ahead of `nowMs` means the clock went back, so it is due. */
    fun due(lastTriedMs: Long, nowMs: Long): Boolean =
        lastTriedMs <= NEVER || lastTriedMs > nowMs || nowMs - lastTriedMs >= intervalMs

    companion object {
        const val INTERVAL_MS = 15 * 60 * 1000L

        private const val NEVER = 0L
    }
}
