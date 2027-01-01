package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Location sharing's messages (internal #532), against docs/dashboard/api.md "Managed phones". */
class LocationTest {

    private val policy = JSONObject("""{"version": 1, "remove": false}""")

    @Test
    fun anOlderBoxsPolicyMeansNoSharing() {
        val plan = BoxPolicy.from(policy).location

        assertFalse(plan.share)
        assertFalse(plan.lock)
    }

    @Test
    fun readsSharingLockedOn() {
        val plan = BoxPolicy.from(JSONObject(policy.toString()).put("location", true).put("location_lock", true)).location

        assertTrue(plan.share)
        assertTrue(plan.lock)
    }

    @Test
    fun aLockWithoutSharingReadsAsOff() {
        val plan = BoxPolicy.from(JSONObject(policy.toString()).put("location_lock", true)).location

        assertFalse(plan.lock)
    }

    private val nowMs = 5_000L

    @Test
    fun aFixIsSentAsWholeNumbers() {
        val fix = LocationFix.of(51.5007292, -0.1246254, 18.4f, 1_700_000_000_000, "fused")!!

        assertEquals(515_007_292L, fix.latitudeE7)
        assertEquals(-1_246_254L, fix.longitudeE7)
        assertEquals(18, fix.accuracyM)
    }

    @Test
    fun onlyANewerFixReplacesTheLast() {
        val gps = LocationFix(1L, 1L, 5, 2_000L, "gps")
        val olderNetwork = LocationFix(2L, 2L, 40, 1_000L, "network")

        assertTrue(gps.replaces(null, nowMs))
        assertTrue(gps.replaces(olderNetwork, nowMs))
        assertFalse(olderNetwork.replaces(gps, nowMs))
        assertFalse(gps.replaces(gps, nowMs))
    }

    @Test
    fun aPositionFromTheFutureIsNeitherKeptNorSent() {
        val future = LocationFix(1L, 1L, 5, nowMs + LocationFix.MAX_AHEAD_MS + 1, "gps")

        assertFalse(future.replaces(null, nowMs))
        assertEquals(LocationReport.State.WAITING, LocationReport.withPosition(future, nowMs, 7L).state)
    }

    @Test
    fun aPositionKeptFromTheFutureGivesWayToARealOne() {
        val future = LocationFix(1L, 1L, 5, nowMs + LocationFix.MAX_AHEAD_MS + 1, "gps")

        assertTrue(LocationFix(2L, 2L, 40, nowMs, "network").replaces(future, nowMs))
    }

    @Test
    fun aClockALittleBehindLosesNoPosition() {
        val fix = LocationFix(1L, 1L, 5, nowMs + LocationFix.MAX_AHEAD_MS, "gps")

        assertTrue(fix.replaces(null, nowMs))
        assertEquals(LocationReport.State.SHARING, LocationReport.withPosition(fix, nowMs, null).state)
    }

    @Test
    fun withoutAPositionYetTheReportIsWaiting() {
        assertEquals(LocationReport.State.WAITING, LocationReport.withPosition(null, nowMs, null).state)
    }

    @Test
    fun aFixTooImpreciseIsDropped() {
        assertNull(LocationFix.of(0.0, 0.0, 200_000f, 1L, "network"))
    }

    @Test
    fun aFixOutsideTheWorldIsRefused() {
        assertThrows(IllegalArgumentException::class.java) {
            LocationFix(900_000_001L, 0L, 1, 1L, "gps")
        }
    }

    @Test
    fun theHeartbeatCarriesThePosition() {
        val fix = LocationFix(515_007_292L, -1_246_254L, 18, 1_700_000_000_000, "fused")
        val json = JSONObject()

        LocationReport(LocationReport.State.SHARING, fix).addTo(json)

        assertEquals("sharing", json.getString("location_state"))
        assertEquals(515_007_292L, json.getLong("location_latitude_e7"))
        assertEquals(-1_246_254L, json.getLong("location_longitude_e7"))
        assertEquals(18, json.getInt("location_accuracy_m"))
        assertEquals(1_700_000_000_000, json.getLong("location_fixed_ms"))
        assertEquals("fused", json.getString("location_provider"))
    }

    @Test
    fun withoutAPositionOnlyTheStateIsSent() {
        val json = JSONObject()

        LocationReport(LocationReport.State.LOCATION_OFF, null).addTo(json)

        assertEquals(setOf("location_state"), json.keys().asSequence().toSet())
        assertEquals("location_off", json.getString("location_state"))
    }

    @Test
    fun aPositionGoesOnlyWithSharing() {
        val fix = LocationFix(0L, 0L, 1, 1L, "gps")

        assertThrows(IllegalArgumentException::class.java) {
            LocationReport(LocationReport.State.WAITING, fix)
        }
        assertThrows(IllegalArgumentException::class.java) {
            LocationReport(LocationReport.State.SHARING, null)
        }
    }
}
