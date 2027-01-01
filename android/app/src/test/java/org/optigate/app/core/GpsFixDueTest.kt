package org.optigate.app.core

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** GPS only every 15 minutes while sharing (internal #532): the chip stays off in between. */
class GpsFixDueTest {

    private val due = GpsFixDue()

    @Test
    fun theFirstCheckInLooks() {
        assertTrue(due.due(lastTriedMs = 0, nowMs = NOW))
    }

    @Test
    fun checkInsInBetweenDontLook() {
        assertFalse(due.due(lastTriedMs = NOW, nowMs = NOW + FIVE_MINUTES))
        assertFalse(due.due(lastTriedMs = NOW, nowMs = NOW + GpsFixDue.INTERVAL_MS - 1))
    }

    @Test
    fun afterFifteenMinutesItLooksAgain() {
        assertTrue(due.due(lastTriedMs = NOW, nowMs = NOW + GpsFixDue.INTERVAL_MS))
    }

    @Test
    fun aClockThatWentBackDoesntStopIt() {
        assertTrue(due.due(lastTriedMs = NOW + FIVE_MINUTES, nowMs = NOW))
    }

    private companion object {
        const val NOW = 1_795_000_000_000L
        const val FIVE_MINUTES = 5 * 60 * 1000L
    }
}
