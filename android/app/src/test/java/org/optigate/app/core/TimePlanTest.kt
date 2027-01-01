package org.optigate.app.core

import java.time.Instant
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The screen time plan, against docs/dashboard/api.md "GET /managed/api/v1/time". */
class TimePlanTest {

    private val chat = InstalledApp("com.example.chat", "Chat", preloaded = false, pausable = true)
    private val game = InstalledApp("com.example.game", "Game", preloaded = false, pausable = true)
    private val books = InstalledApp("com.example.books", "Books", preloaded = false, pausable = true)
    private val clock = InstalledApp("com.example.clock", "Clock", preloaded = true, pausable = true)
    private val settings = InstalledApp("com.example.settings", "Settings", preloaded = true, pausable = false)
    private val dialer = InstalledApp("com.example.dialer", "Phone", preloaded = true, pausable = true)

    private val apps = listOf(chat, game, books, clock, settings, dialer)

    private val allowed = setOf(clock.packageName, dialer.packageName)

    private val calls = setOf(dialer.packageName)

    private val answer = JSONObject(
        """{"version": "0123456789abcdef",
            "periods": [
              {"start": "2026-11-09T20:00:00Z", "end": "2026-11-09T22:00:00Z", "bedtime": false,
               "apps": ["com.example.game", "com.example.clock"]},
              {"start": "2026-11-10T02:00:00Z", "end": "2026-11-10T12:00:00Z", "bedtime": true, "apps": []}
            ],
            "bedtime_apps": ["com.example.books"]}"""
    )

    private val plan = TimePlan.from(answer)

    private fun ms(text: String): Long = Instant.parse(text).toEpochMilli()

    @Test
    fun pausesNothingOutsideAPeriod() {
        val now = ms("2026-11-09T19:00:00Z")

        assertNull(plan.at(now))
        assertTrue(plan.pausedAt(now, apps, allowed, calls).isEmpty())
    }

    @Test
    fun aParentsOffEndsWithThePeriodAtTheLatest() {
        val now = ms("2026-11-09T21:00:00Z")
        val end = ms("2026-11-09T22:00:00Z")

        assertEquals(ms("2026-11-09T21:30:00Z"), plan.offUntil(ms("2026-11-09T21:30:00Z"), now))
        assertEquals(end, plan.offUntil(ms("2026-11-10T12:00:00Z"), now))
        assertNull(plan.offUntil(ms("2026-11-10T12:00:00Z"), end))
    }

    @Test
    fun downtimePausesOnlyItsAppsButNeverAnAllowedOne() {
        val paused = plan.pausedAt(ms("2026-11-09T21:00:00Z"), apps, allowed, calls)

        assertEquals(setOf(game.packageName), paused)
    }

    @Test
    fun bedtimePausesEveryAppButTheAllowedAndBedtimeApps() {
        val paused = plan.pausedAt(ms("2026-11-10T03:00:00Z"), apps, allowed, calls)

        assertEquals(setOf(chat.packageName, game.packageName), paused)
    }

    @Test
    fun onlyTheseAppsPausesEveryOtherButCallsAndAppsAndroidWontPause() {
        val school = TimePlan.Period(0, ms("2026-11-09T22:00:00Z"), bedtime = false, apps = emptySet(),
            only = setOf(books.packageName))

        val paused = TimePlan("v", listOf(school), emptySet()).pausedAt(1, apps, allowed, calls)

        // The clock pauses too: only calls stay, as a parent's Lock leaves them.
        assertEquals(setOf(chat.packageName, game.packageName, clock.packageName), paused)
    }

    @Test
    fun onlyTheseAppsWithNoneLeavesOnlyCalls() {
        val school = TimePlan.Period(0, ms("2026-11-09T22:00:00Z"), bedtime = false, apps = emptySet(), only = emptySet())

        val paused = TimePlan("v", listOf(school), emptySet()).pausedAt(1, apps, allowed, calls)

        assertEquals(setOf(chat.packageName, game.packageName, books.packageName, clock.packageName), paused)
    }

    @Test
    fun aPauseListOnTopOfOnlyTheseAppsPausesItsAppsToo() {
        val school = TimePlan.Period(0, ms("2026-11-09T22:00:00Z"), bedtime = false, apps = setOf(books.packageName),
            only = setOf(books.packageName))

        val paused = TimePlan("v", listOf(school), emptySet()).pausedAt(1, apps, allowed, calls)

        assertTrue(books.packageName in paused)
    }

    @Test
    fun onlyTheseAppsReadsAndStoresBack() {
        val json = JSONObject(
            """{"version": "v", "bedtime_apps": [], "periods": [
                {"start": "2026-11-09T08:00:00Z", "end": "2026-11-09T15:00:00Z", "bedtime": false,
                 "apps": ["com.example.chat"], "only": ["com.example.books"]}]}"""
        )

        val stored = TimePlan.from(TimePlan.from(json).toJson())

        assertEquals(setOf(books.packageName), stored.at(ms("2026-11-09T09:00:00Z"))?.only)
        assertNull(plan.at(ms("2026-11-09T21:00:00Z"))?.only)
    }

    @Test
    fun aPeriodEndsAtItsEnd() {
        assertNull(plan.at(ms("2026-11-09T22:00:00Z")))
        assertEquals(ms("2026-11-09T20:00:00Z"), plan.at(ms("2026-11-09T20:00:00Z"))?.startMs)
    }

    @Test
    fun theNextChangeIsTheNearestStartOrEnd() {
        assertEquals(ms("2026-11-09T20:00:00Z"), plan.nextChangeMs(ms("2026-11-09T19:00:00Z")))
        assertEquals(ms("2026-11-09T22:00:00Z"), plan.nextChangeMs(ms("2026-11-09T20:00:00Z")))
        assertEquals(ms("2026-11-10T12:00:00Z"), plan.nextChangeMs(ms("2026-11-10T03:00:00Z")))
        assertNull(plan.nextChangeMs(ms("2026-11-10T12:00:00Z")))
    }

    @Test
    fun aStoredPlanReadsBack() {
        val stored = TimePlan.from(plan.toJson())
        val now = ms("2026-11-10T03:00:00Z")

        assertEquals(plan.version, stored.version)
        assertEquals(plan.pausedAt(now, apps, allowed, calls), stored.pausedAt(now, apps, allowed, calls))
        assertEquals(plan.nextChangeMs(now), stored.nextChangeMs(now))
    }

    @Test
    fun refusesOverlappingPeriods() {
        val periods = answer.getJSONArray("periods")
        periods.getJSONObject(1).put("start", "2026-11-09T21:00:00Z")

        assertThrows(IllegalArgumentException::class.java) { TimePlan.from(answer) }
    }

    @Test
    fun refusesAMomentThatIsntOne() {
        answer.getJSONArray("periods").getJSONObject(0).put("end", "tonight")

        assertThrows(IllegalArgumentException::class.java) { TimePlan.from(answer) }
    }

    @Test
    fun anOlderBoxMeansNoScreenTime() {
        val before = JSONObject().put("version", 3).put("remove", false)
        val after = JSONObject().put("version", 3).put("remove", false).put("time", "abc")

        assertEquals(TimePlan.NONE, BoxPolicy.from(before).time)
        assertEquals("abc", BoxPolicy.from(after).time)
        assertTrue(TimePlan.EMPTY.pausedAt(ms("2026-11-10T03:00:00Z"), apps, allowed, calls).isEmpty())
    }
}
