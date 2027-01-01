package org.optigate.app.device

import org.junit.Assert.assertEquals
import org.junit.Test
import org.optigate.app.core.MissedReports

class ReportLogTest {

    private val long = "x".repeat(MissedReports.MAX_REASON + 1)

    @Test
    fun aLongErrorIsKeptCut() {
        val log = ReportLog(KeptPreferences())

        log.failed(long, 5_000L)

        assertEquals(MissedReports.MAX_REASON, log.lastError()?.length)
        assertEquals(MissedReports.MAX_REASON, log.missed().reason.length)
    }

    @Test
    fun aLongErrorKeptByAnOlderVersionIsSentCut() {
        val preferences = KeptPreferences()
        preferences.edit().putString("error", long).putInt("missed_count", 1).putLong("missed_since_ms", 5_000L).commit()

        assertEquals(MissedReports.MAX_REASON, ReportLog(preferences).missed().reason.length)
    }
}
