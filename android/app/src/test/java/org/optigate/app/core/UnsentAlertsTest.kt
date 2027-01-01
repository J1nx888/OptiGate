package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The safety alerts the box hasn't taken: when they're worth a check-in, and what the heartbeat says of them. */
class UnsentAlertsTest {

    private fun heartbeat(unsent: UnsentAlerts): JSONObject =
        JSONObject().also { SafetyBacklog(0, null, 0, unsent = unsent).addTo(it) }

    @Test
    fun anAlertIsWorthACheckInOnce() {
        val alerts = NewAlerts()

        assertFalse(alerts.anyIn(emptySet()))
        assertTrue(alerts.anyIn(setOf("a")))
        assertFalse("the box refused it: it waits", alerts.anyIn(setOf("a")))
    }

    @Test
    fun aNewAlertDoesntWaitBehindARefusedOne() {
        val alerts = NewAlerts()
        alerts.anyIn(setOf("a"))

        assertTrue(alerts.anyIn(setOf("a", "b")))
        assertFalse(alerts.anyIn(setOf("a")))
        assertTrue(alerts.anyIn(setOf("a", "c")))
    }

    @Test
    fun theHeartbeatSaysHowManyWaitAndSinceWhen() {
        val json = heartbeat(UnsentAlerts(3, 1_795_800_000_000))

        assertEquals(3, json.getInt("safety_unsent"))
        assertEquals(1_795_800_000_000, json.getLong("safety_unsent_since_ms"))
    }

    @Test
    fun withNoneWaitingTheHeartbeatSaysSo() {
        val json = heartbeat(UnsentAlerts(0, null))

        assertEquals(0, json.getInt("safety_unsent"))
        assertTrue(json.isNull("safety_unsent_since_ms"))
    }

    @Test
    fun theOldestGoesWithACount() {
        assertThrows(IllegalArgumentException::class.java) { UnsentAlerts(0, 1) }
        assertThrows(IllegalArgumentException::class.java) { UnsentAlerts(1, null) }
    }
}
