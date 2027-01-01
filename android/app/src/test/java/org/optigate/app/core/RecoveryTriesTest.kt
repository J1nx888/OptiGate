package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Test

class RecoveryTriesTest {

    private val hourMs = 60L * 60L * 1000L

    private val boot = 7

    private fun failTimes(times: Int, start: RecoveryTries.State = RecoveryTries.State(), atMs: Long = 0): RecoveryTries.State =
        (1..times).fold(start) { state, _ -> RecoveryTries(state).failed(atMs, boot) }

    @Test
    fun nineWrongCodesDontLock() {
        val state = failTimes(RecoveryTries.FAILURES_PER_LOCKOUT - 1)

        assertEquals(0, RecoveryTries(state).lockedForMs(0, boot))
    }

    @Test
    fun theTenthLocksForAnHour() {
        val state = failTimes(RecoveryTries.FAILURES_PER_LOCKOUT, atMs = 1_000)

        assertEquals(hourMs, RecoveryTries(state).lockedForMs(1_000, boot))
        assertEquals(hourMs - 1_000, RecoveryTries(state).lockedForMs(2_000, boot))
        assertEquals(0, RecoveryTries(state).lockedForMs(1_000 + hourMs, boot))
    }

    @Test
    fun eachFurtherLockoutLastsTwiceAsLong() {
        val first = failTimes(RecoveryTries.FAILURES_PER_LOCKOUT)
        val second = failTimes(RecoveryTries.FAILURES_PER_LOCKOUT, first, atMs = hourMs)

        assertEquals(2 * hourMs, RecoveryTries(second).lockedForMs(hourMs, boot))
    }

    @Test
    fun aRebootDuringALockoutStartsItAgain() {
        val state = failTimes(RecoveryTries.FAILURES_PER_LOCKOUT, atMs = 50_000)

        assertEquals(hourMs, RecoveryTries(state).lockedForMs(10, boot + 1))

        val restarted = RecoveryTries(state).restartedAfterBoot(10, boot + 1)
        assertEquals(hourMs - 5, RecoveryTries(restarted).lockedForMs(15, boot + 1))
    }

    @Test
    fun aLockoutStopsGrowing() {
        val many = (1..30).fold(RecoveryTries.State()) { state, _ ->
            failTimes(RecoveryTries.FAILURES_PER_LOCKOUT, state)
        }

        assertEquals(hourMs shl 10, RecoveryTries(many).lockedForMs(0, boot))
    }
}
