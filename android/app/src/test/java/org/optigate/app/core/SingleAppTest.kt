package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Single-app mode (internal #716): its record, the box's End and the heartbeat. */
class SingleAppTest {

    private val startMs = 1_765_000_000_000L

    private val game = "com.example.game"

    @Test
    fun itLastsUntilItEnds() {
        val on = SingleApp(game, startMs)

        assertTrue(on.active())
        assertNull(on.endMs)

        val ended = on.ended(startMs + 1, SingleApp.Ending.ON_PHONE)

        assertFalse(ended.active())
        assertEquals(startMs + 1, ended.endMs)
        assertThrows(IllegalStateException::class.java) { ended.ended(startMs + 2, SingleApp.Ending.PARENT) }
    }

    @Test
    fun anEndBeforeTheStartCountsAsTheStart() {
        assertEquals(startMs, SingleApp(game, startMs).ended(startMs - 1, SingleApp.Ending.STOPPED).endMs)
    }

    @Test
    fun aBadRecordIsRefused() {
        assertThrows(IllegalArgumentException::class.java) { SingleApp("", startMs) }
        assertThrows(IllegalArgumentException::class.java) { SingleApp(game, 0) }
        assertThrows(IllegalArgumentException::class.java) { SingleApp(game, startMs, startMs + 1, null) }
        assertThrows(IllegalArgumentException::class.java) { SingleApp(game, startMs, null, SingleApp.Ending.PAUSED) }
    }

    @Test
    fun itReadsBackWhatItWrites() {
        for (how in SingleApp.Ending.values()) {
            val read = SingleApp.from(SingleApp(game, startMs).ended(startMs + 5, how).toJson())

            assertEquals(game, read.packageName)
            assertEquals(startMs + 5, read.endMs)
            assertEquals(how, read.ending)
        }

        assertTrue(SingleApp.from(SingleApp(game, startMs).toJson()).active())
        assertThrows(IllegalArgumentException::class.java) {
            SingleApp.from(SingleApp(game, startMs).toJson().put("end_ms", startMs).put("ending", "nobody"))
        }
    }

    @Test
    fun onlyAnEndingAwayFromTheOwnerLocksTheScreen() {
        val locking = SingleApp.Ending.values().filter { it.awayFromOwner }.toSet()

        assertEquals(setOf(SingleApp.Ending.FROM_DASHBOARD, SingleApp.Ending.PAUSED), locking)
    }

    @Test
    fun theBoxCanAskToEndIt() {
        val policy = JSONObject().put("version", 1).put("remove", false)

        assertNull(BoxPolicy.from(policy).singleAppEnd)
        assertNull(BoxPolicy.from(policy.put("single_app_end", JSONObject.NULL)).singleAppEnd)
        assertEquals(startMs, BoxPolicy.from(policy.put("single_app_end", startMs)).singleAppEnd)
    }

    @Test
    fun theHeartbeatCarriesTheLastOne() {
        val never = JSONObject(String(heartbeat(null).body(), Charsets.UTF_8))
        val on = JSONObject(String(heartbeat(SingleApp(game, startMs)).body(), Charsets.UTF_8))

        assertFalse(never.has("single_app"))
        assertEquals(game, on.getJSONObject("single_app").getString("package"))
        assertTrue(on.getJSONObject("single_app").isNull("ending"))
    }

    private fun heartbeat(singleApp: SingleApp?): Heartbeat =
        Heartbeat(
            alwaysOn = true,
            lockdown = true,
            policyVersion = 1,
            appVersion = "0.1.0",
            batteryPercent = 50,
            batteryUnrestricted = true,
            dozeExempt = true,
            phoneTimeMs = startMs,
            uptimeSeconds = 1,
            missed = MissedReports.NONE,
            location = null,
            debugging = false,
            safety = SafetyReport.OFF,
            update = UpdateReport(null, UpdateRoom(0)),
            singleApp = singleApp,
        )
}
