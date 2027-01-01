package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The emergency bypass: its record, the phone's log of them, the narrowed tunnel and the box's end signal. */
class BypassTest {

    private val startMs = 1_765_000_000_000L

    private val hourMs = 60L * 60L * 1000L

    private val enrolAnswer = JSONObject(
        """{"address": "10.77.0.5", "resolver": "10.77.0.1", "box_public_key": "Qk9YS0VZ",
            "endpoint": "home.example.net:51820", "mtu": 1420, "keepalive_seconds": 25}"""
    )

    @Test
    fun aTimedBypassIsDueAtItsEnd() {
        val bypass = Bypass(startMs, startMs + hourMs, UnlockCode.PARENT_CODE)

        assertTrue(bypass.active())
        assertFalse(bypass.untilBack())
        assertFalse(bypass.dueAt(startMs + hourMs - 1))
        assertTrue(bypass.dueAt(startMs + hourMs))
    }

    @Test
    fun untilBackIsNeverDue() {
        val bypass = Bypass(startMs, null, UnlockCode.RECOVERY_CODE)

        assertTrue(bypass.untilBack())
        assertFalse(bypass.dueAt(startMs + 100 * hourMs))
    }

    @Test
    fun anEndedBypassKeepsHowItEnded() {
        val ended = Bypass(startMs, null, UnlockCode.PARENT_CODE).ended(startMs + hourMs, Bypass.Ending.BOX_BACK)

        assertFalse(ended.active())
        assertEquals(startMs + hourMs, ended.endMs)
        assertEquals(Bypass.Ending.BOX_BACK, ended.ending)
        assertFalse(ended.dueAt(startMs + 2 * hourMs))
        assertThrows(IllegalStateException::class.java) { ended.ended(startMs, Bypass.Ending.TIME_UP) }
    }

    @Test
    fun anEndBeforeTheStartIsTheStart() {
        val ended = Bypass(startMs, null, UnlockCode.PARENT_CODE).ended(startMs - 1, Bypass.Ending.ON_PHONE)

        assertEquals(startMs, ended.endMs)
    }

    @Test
    fun badRecordsAreRefused() {
        assertThrows(IllegalArgumentException::class.java) { Bypass(0L, null, UnlockCode.PARENT_CODE) }
        assertThrows(IllegalArgumentException::class.java) { Bypass(startMs, startMs, UnlockCode.PARENT_CODE) }
        assertThrows(IllegalArgumentException::class.java) {
            Bypass(startMs, null, UnlockCode.PARENT_CODE, endMs = startMs + 1)
        }
    }

    @Test
    fun aRecordReadsBackAsWritten() {
        val ended = Bypass(startMs, startMs + hourMs, UnlockCode.RECOVERY_CODE)
            .ended(startMs + hourMs, Bypass.Ending.TIME_UP)
        val json = ended.toJson()
        val read = Bypass.from(JSONObject(json.toString()))

        assertEquals("recovery_code", json.getString("code"))
        assertEquals("time_up", json.getString("ending"))
        assertEquals(ended.startMs, read.startMs)
        assertEquals(ended.untilMs, read.untilMs)
        assertEquals(ended.code, read.code)
        assertEquals(ended.endMs, read.endMs)
        assertEquals(ended.ending, read.ending)
    }

    @Test
    fun anActiveRecordSendsNullsForItsEnd() {
        val json = Bypass(startMs, null, UnlockCode.PARENT_CODE).toJson()

        assertTrue(json.isNull("until_ms"))
        assertTrue(json.isNull("end_ms"))
        assertTrue(json.isNull("ending"))
    }

    @Test
    fun theHistoryHasOneActiveBypassAtMost() {
        val history = BypassHistory.EMPTY.started(Bypass(startMs, null, UnlockCode.PARENT_CODE))

        assertEquals(startMs, history.current()?.startMs)
        assertThrows(IllegalStateException::class.java) {
            history.started(Bypass(startMs + 1, null, UnlockCode.PARENT_CODE))
        }

        val ended = history.ended(startMs + hourMs, Bypass.Ending.BOX_BACK)
        assertNull(ended.current())
        assertEquals(Bypass.Ending.BOX_BACK, ended.recent().single().ending)
    }

    @Test
    fun endingWithNoneActiveChangesNothing() {
        assertSame(BypassHistory.EMPTY, BypassHistory.EMPTY.ended(startMs, Bypass.Ending.TIME_UP))
    }

    @Test
    fun theHistoryKeepsTheNewestAndShowsAFew() {
        var history = BypassHistory.EMPTY

        for (index in 0 until 25) {
            val atMs = startMs + index * hourMs
            history = history
                .started(Bypass(atMs, null, UnlockCode.PARENT_CODE))
                .ended(atMs + 1, Bypass.Ending.BOX_BACK)
        }

        val read = BypassHistory.from(history.toJson())
        assertEquals(20, read.toJson().length())
        assertEquals(5, read.recent().size)
        assertEquals(startMs + 24 * hourMs, read.recent().first().startMs)
    }

    @Test
    fun aHistoryWithAnOldActiveBypassIsRefused() {
        val old = Bypass(startMs, null, UnlockCode.PARENT_CODE)
        val newer = Bypass(startMs + hourMs, null, UnlockCode.PARENT_CODE)
            .ended(startMs + 2 * hourMs, Bypass.Ending.ON_PHONE)

        assertThrows(IllegalArgumentException::class.java) { BypassHistory(listOf(newer, old)) }
    }

    @Test
    fun oneStartsAfterAnotherThatWasRecordedWithTheClockAhead() {
        val ahead = Bypass(startMs + 24 * hourMs, null, UnlockCode.PARENT_CODE)
            .ended(startMs + 25 * hourMs, Bypass.Ending.BOX_BACK)
        val history = BypassHistory(listOf(ahead)).started(Bypass(startMs, null, UnlockCode.PARENT_CODE))

        assertEquals(startMs, history.current()?.startMs)

        val read = BypassHistory.from(history.toJson()).ended(startMs + hourMs, Bypass.Ending.ON_PHONE)
        assertNull(read.current())
        assertEquals(listOf(startMs, startMs + 24 * hourMs), read.recent().map { it.startMs })
    }

    @Test
    fun theNarrowTunnelRoutesOnlyTheBoxAndUsesTheBackupFilter() {
        val text = TunnelSettings.from(enrolAnswer).configText("UFJJVkFURQ==", TunnelScope.BoxOnly("192.168.1.200"))

        assertTrue(text.contains("AllowedIPs = 192.168.1.200/32, 10.77.0.1/32\n"))
        assertTrue(text.contains("DNS = 1.1.1.3, 1.0.0.3\n"))
        assertTrue(text.contains("Address = 10.77.0.5/32\n"))
    }

    @Test
    fun theFullTunnelIsUnchanged() {
        val settings = TunnelSettings.from(enrolAnswer)

        assertEquals(settings.configText("UFJJVkFURQ=="), settings.configText("UFJJVkFURQ==", TunnelScope.Everything))
        assertThrows(IllegalArgumentException::class.java) { TunnelScope.BoxOnly("box.example.net") }
        assertEquals(TunnelScope.BoxOnly("192.168.1.200"), TunnelScope.BoxOnly("192.168.1.200"))
    }

    @Test
    fun theBoxCanAskToEndABypass() {
        val policy = JSONObject().put("version", 1).put("remove", false)

        assertFalse(BoxPolicy.from(policy).bypassEnd)
        assertTrue(BoxPolicy.from(policy.put("bypass_end", true)).bypassEnd)
    }

    @Test
    fun theHeartbeatCarriesTheBypasses() {
        val bypass = Bypass(startMs, null, UnlockCode.PARENT_CODE)
        val none = JSONObject(String(heartbeat(emptyList()).body(), Charsets.UTF_8))
        val some = JSONObject(String(heartbeat(listOf(bypass)).body(), Charsets.UTF_8))

        assertFalse(none.has("bypasses"))
        assertEquals(startMs, some.getJSONArray("bypasses").getJSONObject(0).getLong("start_ms"))
    }

    private fun heartbeat(bypasses: List<Bypass>): Heartbeat =
        Heartbeat(
            alwaysOn = true,
            lockdown = bypasses.isEmpty(),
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
            bypasses = bypasses,
        )
}
