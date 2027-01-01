package org.optigate.app.device

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.MissedReports

/** A CA Android won't install is shown and tried again, and nothing else stops for it (internal #819). */
class PhoneCaTest {

    private val nowMs = 1_765_000_000_000L

    private val ca = CaCertificate(
        checkNotNull(javaClass.getResourceAsStream("/test-ca.pem")).use { it.readBytes() }
    )

    private val log = ReportLog(KeptPreferences())

    private var accepts = false

    private val phoneCa = PhoneCa(
        object : CaInstaller {
            override fun installCa(ca: CaCertificate): Boolean = accepts
        },
        log,
    )

    @Test
    fun aRefusedCaIsShownAndAskedForAgainAtTheNextCheckIn() {
        log.caChecked(nowMs)

        assertFalse(phoneCa.install(ca))

        assertEquals(ReportLog.CA_NOT_INSTALLED, log.lastError())
        assertEquals("due, though it was looked at today", 0L, log.caCheckedAtMs())
        assertEquals("the reports themselves got through", MissedReports.NONE, log.missed())
    }

    @Test
    fun anInstalledCaLeavesTheLogAlone() {
        accepts = true
        log.caChecked(nowMs)

        assertTrue(phoneCa.install(ca))

        assertNull(log.lastError())
        assertEquals(nowMs, log.caCheckedAtMs())
    }
}
