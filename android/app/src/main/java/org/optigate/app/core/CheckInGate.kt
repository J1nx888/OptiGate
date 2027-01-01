package org.optigate.app.core

/**
 * When the child's "Check in now" may run (internal #450): never while one is
 * running, and not again within a short cooldown of the last, so tapping
 * can't flood the box. Timed on the phone's time since boot.
 */
class CheckInGate(private val sinceBootMs: () -> Long) {

    private var running = false

    private var startedAtMs = NEVER

    /** Whether a check-in may start now; if so, it counts as started. */
    @Synchronized
    fun tryStart(): Boolean {
        val now = sinceBootMs()

        if (running || (startedAtMs != NEVER && now - startedAtMs < COOLDOWN_MS)) {
            return false
        }

        running = true
        startedAtMs = now
        return true
    }

    @Synchronized
    fun finish() {
        running = false
    }

    private companion object {
        const val NEVER = -1L
        const val COOLDOWN_MS = 30L * 1000L
    }
}
