package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Test

class RequestClockTest {

    @Test
    fun usesTheWallClockWhenItIsAhead() {
        val clock = RequestClock({ 5_000 }, 1_000)

        assertEquals(5_000, clock.next())
    }

    @Test
    fun goesUpWithinOneMillisecond() {
        val clock = RequestClock({ 5_000 }, 0)

        assertEquals(5_000, clock.next())
        assertEquals(5_001, clock.next())
        assertEquals(5_002, clock.next())
    }

    @Test
    fun goesUpWhenTheWallClockStepsBack() {
        var now = 9_000L
        val clock = RequestClock({ now }, 0)
        clock.next()

        now = 8_000

        assertEquals(9_001, clock.next())
    }

    @Test
    fun aClockThatWasOnceFarAheadDoesntHoldUpLaterRequests() {
        // The box refuses a time over 5 minutes from its own, so the saved one would be refused for a day (internal #819).
        val nowMs = 1_765_000_000_000L
        val clock = RequestClock({ nowMs }, nowMs + 24L * 60L * 60L * 1000L)

        assertEquals(nowMs, clock.next())
        assertEquals(nowMs + 1, clock.next())
    }

    @Test
    fun aTimeTheBoxMayHaveTakenStillCounts() {
        val nowMs = 1_765_000_000_000L
        val aheadMs = 5L * 60L * 1000L
        val clock = RequestClock({ nowMs }, nowMs + aheadMs)

        assertEquals(nowMs + aheadMs + 1, clock.next())
    }
}
