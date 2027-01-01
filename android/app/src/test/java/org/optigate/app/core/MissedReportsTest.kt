package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MissedReportsTest {

    @Test
    fun noneIsNothingToReport() {
        assertFalse(MissedReports.NONE.any())
    }

    @Test
    fun theFirstFailureStartsTheCount() {
        val missed = MissedReports.NONE.plus("offline", 5_000L)

        assertTrue(missed.any())
        assertEquals(1, missed.count)
        assertEquals(5_000L, missed.sinceMs)
        assertEquals("offline", missed.reason)
    }

    @Test
    fun laterFailuresKeepTheFirstTimeAndTheLastReason() {
        val missed = MissedReports.NONE.plus("offline", 5_000L).plus("timed out", 9_000L)

        assertEquals(2, missed.count)
        assertEquals(5_000L, missed.sinceMs)
        assertEquals("timed out", missed.reason)
    }

    @Test
    fun aLongReasonIsCut() {
        val missed = MissedReports.NONE.plus("x".repeat(MissedReports.MAX_REASON + 50), 1L)

        assertEquals(MissedReports.MAX_REASON, missed.reason.length)
    }
}
