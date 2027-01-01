package org.optigate.app.core

import java.time.Instant
import java.time.LocalDate
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Daily limits, against docs/dashboard/api.md "GET /managed/api/v1/limits"
 * and "POST /managed/api/v1/usage".
 */
class LimitsTest {

    private val game = "com.example.game"
    private val chat = "com.example.chat"

    private val today = LocalDate.parse("2026-11-09")

    private val plan = LimitPlan.from(
        JSONObject(
            """{"version": "0123456789abcdef", "time_zone": "America/New_York",
                "days": [{"date": "2026-11-08", "minutes": null},
                         {"date": "2026-11-09", "minutes": 60},
                         {"date": "2026-11-10", "minutes": null}],
                "apps": [{"package": "com.example.game", "minutes": 30}]}"""
        )
    )

    private val share = LimitShare.from(
        JSONObject(
            """{"date": "2026-11-09",
                "others": {"total": 10, "apps": {"com.example.game": 5}},
                "extra": {"total": 15, "apps": {}},
                "requests": [{"id": 3, "package": null, "status": "declined", "minutes": null},
                             {"id": 4, "package": null, "status": "granted", "minutes": 15},
                             {"id": 5, "package": "com.example.game", "status": "waiting", "minutes": null}]}"""
        )
    )

    private fun ms(text: String): Long = Instant.parse(text).toEpochMilli()

    private fun minutes(count: Long): Long = count * Allowance.MINUTE_MS

    @Test
    fun theDayStartsAtMidnightInTheHouseholdZone() {
        // 03:00 UTC is still the evening before in New York.
        assertEquals(LocalDate.parse("2026-11-08"), plan.today(ms("2026-11-09T03:00:00Z")))
        assertEquals(ms("2026-11-09T05:00:00Z"), plan.startOfDayMs(ms("2026-11-09T12:00:00Z")))
    }

    @Test
    fun aDayWithoutMinutesIsLimitedOnlyByItsApps() {
        assertNull(plan.minutesOn(LocalDate.parse("2026-11-10")))
        assertTrue(plan.limited(LocalDate.parse("2026-11-10")))
        assertFalse(LimitPlan.EMPTY.limited(today))
    }

    @Test
    fun thePlanReadsBackFromItsCopy() {
        val copy = LimitPlan.from(plan.toJson())

        assertEquals(plan.version, copy.version)
        assertEquals(60, copy.minutesOn(today))
        assertNull(copy.minutesOn(LocalDate.parse("2026-11-08")))
        assertEquals(mapOf(game to 30), copy.apps)
    }

    @Test
    fun refusesALimitOverADay() {
        assertThrows(IllegalArgumentException::class.java) {
            LimitPlan.from(plan.toJson().put("apps", org.json.JSONArray().put(JSONObject().put("package", game).put("minutes", 1441))))
        }
    }

    @Test
    fun extraTimeAddsAndOtherPhonesTakeAway() {
        // 60 + 15 extra - 10 on other phones - 50 here leaves 15.
        val allowance = Allowance(plan, share, today, mapOf(chat to minutes(50)))

        assertEquals(minutes(15), allowance.phoneLeftMs())
        assertFalse(allowance.phoneUp())
    }

    @Test
    fun thePhoneIsUpWhenItsTimeRunsOut() {
        val allowance = Allowance(plan, share, today, mapOf(chat to minutes(65)))

        assertTrue(allowance.phoneUp())
    }

    @Test
    fun anAppIsUpAtItsOwnLimitAcrossPhones() {
        // 30 - 5 on other phones - 25 here.
        val allowance = Allowance(plan, share, today, mapOf(game to minutes(25)))

        assertEquals(setOf(game), allowance.appsUp())
        assertFalse(allowance.phoneUp())
    }

    @Test
    fun aShareFromAnotherDayCountsForNothing() {
        val tomorrow = LocalDate.parse("2026-11-10")
        val stale = share.on(tomorrow)

        assertEquals(0, stale.extra.total)
        assertEquals(0, stale.others.of(game))
        assertTrue(stale.requests.isEmpty())
    }

    @Test
    fun theLatestRequestIsTheAnswerShown() {
        assertEquals(TimeRequest.Status.GRANTED, share.latest(null)?.status)
        assertEquals(TimeRequest.Status.WAITING, share.latest(game)?.status)
        assertNull(share.latest(chat))
        assertEquals(listOf(4L), share.granted().map { it.id })
    }

    @Test
    fun aNewRequestReplacesTheOneWithItsId() {
        val answered = share.withRequest(TimeRequest(5, game, TimeRequest.Status.DECLINED, null))

        assertEquals(3, answered.requests.size)
        assertEquals(TimeRequest.Status.DECLINED, answered.latest(game)?.status)
        assertEquals(TimeRequest.Status.DECLINED, LimitShare.from(answered.toJson()).latest(game)?.status)
    }

    @Test
    fun refusesAGrantWithoutMinutes() {
        assertThrows(IllegalArgumentException::class.java) {
            TimeRequest(1, null, TimeRequest.Status.GRANTED, null)
        }
    }

    @Test
    fun theUsageReportRoundsToMinutes() {
        val body = JSONObject(String(UsageReport(today, true, mapOf(game to 89_000L, chat to 20_000L)).body()))

        assertEquals("2026-11-09", body.getString("date"))
        assertTrue(body.getBoolean("usage_access"))

        val apps = body.getJSONArray("apps")
        val sent = (0 until apps.length()).associate { apps.getJSONObject(it).getString("package") to apps.getJSONObject(it).getInt("minutes") }
        assertEquals(mapOf(game to 1, chat to 0), sent)
    }
}
