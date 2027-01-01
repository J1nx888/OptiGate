package org.optigate.app.core

import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdateDueTest {

    private val due = UpdateDue(installedVersion = 16L)

    private val hourMs = 60L * 60L * 1000L

    private val dayMs = 24L * hourMs

    @Test
    fun theFirstReportChecks() {
        assertTrue(due.claim(nowMs = 0L, offeredVersion = null, full = false))
    }

    @Test
    fun laterReportsWaitADay() {
        due.claim(nowMs = 0L, offeredVersion = null, full = false)

        assertFalse(due.claim(nowMs = hourMs, offeredVersion = null, full = false))
        assertTrue(due.claim(nowMs = dayMs, offeredVersion = null, full = false))
    }

    @Test
    fun aNewerVersionOnOfferChecksAtOnceButOnlyOnce() {
        due.claim(nowMs = 0L, offeredVersion = 16L, full = false)

        assertTrue(due.claim(nowMs = hourMs, offeredVersion = 18L, full = false))
        assertFalse(due.claim(nowMs = 2L * hourMs, offeredVersion = 18L, full = false))
        assertTrue(due.claim(nowMs = 3L * hourMs, offeredVersion = 19L, full = false))
    }

    @Test
    fun theInstalledOrAnOlderVersionDoesNot() {
        due.claim(nowMs = 0L, offeredVersion = null, full = false)

        assertFalse(due.claim(nowMs = hourMs, offeredVersion = 16L, full = false))
        assertFalse(due.claim(nowMs = hourMs, offeredVersion = 12L, full = false))
    }

    @Test
    fun aFullCheckInAlwaysChecks() {
        due.claim(nowMs = 0L, offeredVersion = 18L, full = false)

        assertTrue(due.claim(nowMs = hourMs, offeredVersion = 18L, full = true))
        assertTrue(due.claim(nowMs = hourMs, offeredVersion = null, full = true))
    }

    @Test
    fun aClockSetBackDoesntHoldTheNextCheckBack() {
        due.claim(nowMs = 400L * dayMs, offeredVersion = null, full = false)

        assertTrue(due.claim(nowMs = dayMs, offeredVersion = null, full = false))
        assertFalse(due.claim(nowMs = dayMs + hourMs, offeredVersion = null, full = false))
    }

    @Test
    fun theNextCheckIsADayAfterTheLastTry() {
        due.claim(nowMs = 23L * hourMs, offeredVersion = 18L, full = false)
        due.waitFrom(0L)

        assertFalse(due.claim(nowMs = dayMs - 1L, offeredVersion = 18L, full = false))
        assertTrue(due.claim(nowMs = dayMs, offeredVersion = 18L, full = false))
    }

    @Test
    fun theInstalledVersionMustBePositive() {
        assertThrows(IllegalArgumentException::class.java) { UpdateDue(installedVersion = 0L) }
    }
}
