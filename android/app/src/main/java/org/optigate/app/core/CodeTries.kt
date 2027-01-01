package org.optigate.app.core

/**
 * The one count of wrong parent and recovery codes (RecoveryTries), kept
 * through restarts by `load` and `save`. The screen looks at it while a
 * code is checked, so each read and save happens whole, and only a change
 * is saved: neither can undo the other's (internal #819).
 *
 * A try counts as wrong from before its code is compared until it proves
 * right, so ending the app in between doesn't give it back.
 */
class CodeTries(
    private val load: () -> RecoveryTries.State,
    private val save: (RecoveryTries.State) -> Unit,
    private val sinceBootMs: () -> Long,
    private val boot: () -> Int,
) {

    @Synchronized
    fun lockedForMs(): Long = RecoveryTries(standing()).lockedForMs(sinceBootMs(), boot())

    /** Counts one more; false during a lockout, when no code may be tried. */
    @Synchronized
    fun begin(): Boolean {
        val standing = standing()
        val tries = RecoveryTries(standing)

        if (tries.lockedForMs(sinceBootMs(), boot()) > 0) {
            return false
        }

        keep(standing, tries.failed(sinceBootMs(), boot()))
        return true
    }

    /** The code was right: the count starts again. */
    @Synchronized
    fun right() {
        keep(load(), RecoveryTries.State())
    }

    /** With a lockout restarted if the phone rebooted during it. */
    private fun standing(): RecoveryTries.State {
        val state = load()

        return RecoveryTries(state).restartedAfterBoot(sinceBootMs(), boot()).also { keep(state, it) }
    }

    private fun keep(before: RecoveryTries.State, now: RecoveryTries.State) {
        if (now != before) {
            save(now)
        }
    }
}
