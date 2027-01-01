package org.optigate.app.core

/**
 * How many wrong recovery codes may be typed: ten, then the app refuses
 * codes for an hour, and each further lockout lasts twice as long.
 *
 * Time is the phone's time since boot, which a child can't set. A reboot
 * during a lockout starts it again from the beginning.
 */
class RecoveryTries(private val state: State) {

    data class State(
        val failures: Int = 0,
        val lockouts: Int = 0,
        val lockedAtMs: Long = 0,
        val lockedBoot: Int = NO_BOOT,
    ) {
        init {
            require(failures in 0 until FAILURES_PER_LOCKOUT) { "failures out of range" }
            require(lockouts >= 0) { "negative lockouts" }
        }
    }

    /** Milliseconds left in the current lockout, 0 when codes may be typed. */
    fun lockedForMs(sinceBootMs: Long, boot: Int): Long {
        if (state.lockouts == 0 || state.lockedBoot == NO_BOOT) {
            return 0
        }

        if (boot != state.lockedBoot) {
            return lockoutMs()
        }

        return maxOf(0, state.lockedAtMs + lockoutMs() - sinceBootMs)
    }

    /** The state to keep when a reboot has restarted the lockout. */
    fun restartedAfterBoot(sinceBootMs: Long, boot: Int): State =
        if (state.lockedBoot != NO_BOOT && boot != state.lockedBoot) {
            state.copy(lockedAtMs = sinceBootMs, lockedBoot = boot)
        } else {
            state
        }

    fun failed(sinceBootMs: Long, boot: Int): State {
        val failures = state.failures + 1

        if (failures < FAILURES_PER_LOCKOUT) {
            return state.copy(failures = failures)
        }

        return State(
            failures = 0,
            lockouts = state.lockouts + 1,
            lockedAtMs = sinceBootMs,
            lockedBoot = boot,
        )
    }

    private fun lockoutMs(): Long {
        val doublings = minOf(state.lockouts - 1, MAX_DOUBLINGS)
        return FIRST_LOCKOUT_MS shl doublings
    }

    companion object {
        const val FAILURES_PER_LOCKOUT = 10
        const val NO_BOOT = -1

        private const val FIRST_LOCKOUT_MS = 60L * 60L * 1000L

        // A lockout stops growing at 2^10 hours, about six weeks.
        private const val MAX_DOUBLINGS = 10
    }
}
