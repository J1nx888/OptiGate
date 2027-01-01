package org.optigate.app.core

/**
 * A parent's pause or lock of this phone (internal #449, #448), from the
 * heartbeat's policy: `hold` is "pause", "lock" or null. Paused, only the
 * apps bedtime leaves work; locked, only calls. It lasts until a parent
 * ends it, so the phone keeps it with no signal.
 */
enum class Hold(val key: String) {
    PAUSE("pause"),
    LOCK("lock");

    /**
     * The apps this hold pauses. `allowed` is what bedtime never pauses
     * (dialer, texts, clock, this app); `calls` is the dialer and this app.
     */
    fun paused(apps: List<InstalledApp>, plan: TimePlan, allowed: Set<String>, calls: Set<String>): Set<String> =
        when (this) {
            PAUSE -> plan.bedtimePaused(apps, allowed)
            LOCK -> InstalledApp.pausable(apps) - calls
        }

    companion object {
        /** `key` null is no hold; an unknown one is refused, as the rest of an unreadable policy is. */
        fun from(key: String?): Hold? {
            if (key == null) {
                return null
            }

            return requireNotNull(values().find { it.key == key }) { "unknown hold" }
        }
    }
}
