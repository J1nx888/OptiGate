package org.optigate.app.core

import java.time.LocalDate
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The child's Today's time card (internal #481). */
class TimeTodayTest {

    private val game = "com.example.game"
    private val chat = "com.example.chat"
    private val today = LocalDate.parse("2026-11-09")
    private val labels = mapOf(game to "A Game", chat to "Chat")

    private fun plan(phoneMinutes: String, apps: String = """[{"package": "$game", "minutes": 30}]""") =
        LimitPlan.from(
            JSONObject(
                """{"version": "0123456789abcdef", "time_zone": "America/New_York",
                    "days": [{"date": "2026-11-09", "minutes": $phoneMinutes}],
                    "apps": $apps}"""
            )
        )

    private fun share(extraTotal: Int = 0, extraApps: String = "{}", requests: String = "[]") =
        LimitShare.from(
            JSONObject(
                """{"date": "2026-11-09",
                    "others": {"total": 10, "apps": {}},
                    "extra": {"total": $extraTotal, "apps": $extraApps},
                    "requests": $requests}"""
            )
        )

    private fun minutes(count: Long): Long = count * Allowance.MINUTE_MS

    @Test
    fun timeLeftCountsThisPhoneTheOthersAndExtraTime() {
        val time = TimeToday.of(plan("60"), share(extraTotal = 15), today, mapOf(game to minutes(20)), labels, true)

        assertTrue(time.limited)
        val phone = time.phone!!
        assertEquals(45L, phone.leftMinutes)
        assertFalse(phone.up)
        assertTrue(phone.canAsk)
        assertEquals(listOf("A Game"), time.apps.map { it.label })
        assertEquals(10L, time.apps.single().leftMinutes)
    }

    @Test
    fun usedUpShowsZeroAndUp() {
        val time = TimeToday.of(plan("30"), share(), today, mapOf(game to minutes(40)), labels, true)

        assertEquals(0L, time.phone!!.leftMinutes)
        assertTrue(time.phone!!.up)
        assertTrue(time.apps.single().up)
    }

    @Test
    fun aWaitingRequestCantBeAskedAgain() {
        val time = TimeToday.of(
            plan("30"),
            share(requests = """[{"id": 7, "package": null, "status": "waiting", "minutes": null}]"""),
            today, emptyMap(), labels, true,
        )

        assertEquals(TimeRequest.Status.WAITING, time.phone!!.request!!.status)
        assertFalse(time.phone!!.canAsk)
        assertTrue(time.apps.single().canAsk)
    }

    @Test
    fun aDeclinedRequestCanBeAskedAgain() {
        val time = TimeToday.of(
            plan("30"),
            share(requests = """[{"id": 7, "package": null, "status": "declined", "minutes": null}]"""),
            today, emptyMap(), labels, true,
        )

        assertTrue(time.phone!!.canAsk)
    }

    @Test
    fun aWholeDayOfExtraTimeIsNoLimitToday() {
        val time = TimeToday.of(
            plan("30"), share(extraTotal = 1440, extraApps = """{"$game": 1440}"""), today,
            mapOf(game to minutes(500)), labels, true,
        )

        assertTrue(time.phone!!.unlimited)
        assertFalse(time.phone!!.up)
        assertFalse(time.phone!!.canAsk)
        assertTrue(time.apps.single().unlimited)
    }

    @Test
    fun aDayWithoutAPhoneLimitHasOnlyItsApps() {
        val time = TimeToday.of(plan("null"), share(), today, emptyMap(), labels, true)

        assertNull(time.phone)
        assertTrue(time.limited)
        assertEquals(1, time.apps.size)
    }

    @Test
    fun noLimitsAtAll() {
        val time = TimeToday.of(LimitPlan.EMPTY, LimitShare.empty(today), today, emptyMap(), labels, true)

        assertFalse(time.limited)
        assertNull(time.phone)
        assertTrue(time.apps.isEmpty())
    }

    @Test
    fun anAppTheLabelsDontKnowShowsByItsPackage() {
        val time = TimeToday.of(plan("null"), share(), today, emptyMap(), emptyMap(), false)

        assertEquals(game, time.apps.single().label)
        assertFalse(time.counting)
    }
}
