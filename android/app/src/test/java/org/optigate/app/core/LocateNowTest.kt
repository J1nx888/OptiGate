package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Locate now and the held connection's messages (internal #532), against docs/dashboard/api.md "Managed phones". */
class LocateNowTest {

    private val policy = JSONObject("""{"version": 1, "remove": false}""")

    @Test
    fun anOlderBoxsPolicyHasNoLocateNow() {
        assertNull(BoxPolicy.from(policy).locate)
        assertNull(BoxPolicy.from(JSONObject(policy.toString()).put("locate", JSONObject.NULL)).locate)
    }

    @Test
    fun readsTheLocateNowWaiting() {
        val locate = BoxPolicy.from(JSONObject(policy.toString()).put("locate", 1_763_900_000_000L)).locate

        assertEquals(1_763_900_000_000L, locate)
    }

    @Test
    fun theHeartbeatSaysWhichLocateNowItAnswers() {
        val fix = LocationFix(515_007_292L, -1_246_254L, 6, 1_763_900_010_000, "gps")
        val json = JSONObject()

        LocationReport(LocationReport.State.SHARING, fix, 1_763_900_000_000L).addTo(json)

        assertEquals(1_763_900_000_000L, json.getLong("location_located"))
    }

    @Test
    fun withoutALocateNowNoAnswerIsSent() {
        val fix = LocationFix(0L, 0L, 1, 1L, "gps")
        val json = JSONObject()

        LocationReport(LocationReport.State.SHARING, fix).addTo(json)

        assertFalse(json.has("location_located"))
    }

    @Test
    fun aLocateNowIsAPositiveTime() {
        val fix = LocationFix(0L, 0L, 1, 1L, "gps")

        assertThrows(IllegalArgumentException::class.java) {
            LocationReport(LocationReport.State.SHARING, fix, 0L)
        }
    }

    @Test
    fun readsTheHeldConnectionsAnswer() {
        val answer = ChannelAnswer.from(JSONObject("""{"check_in": true, "seen": 1763900000000}"""))

        assertTrue(answer.checkIn)
        assertEquals(1_763_900_000_000L, answer.seen)
    }

    @Test
    fun nothingNewMeansNoCheckIn() {
        val answer = ChannelAnswer.from(JSONObject("""{"check_in": false, "seen": 0}"""))

        assertFalse(answer.checkIn)
        assertEquals(0L, answer.seen)
    }
}
