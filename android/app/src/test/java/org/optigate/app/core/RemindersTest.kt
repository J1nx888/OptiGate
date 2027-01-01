package org.optigate.app.core

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The child's reminders 15, 5 and 1 minute ahead (internal #717). */
class RemindersTest {

    private val game = InstalledApp("com.example.game", "Game", preloaded = false, pausable = true)

    private val start = Instant.parse("2026-12-14T21:00:00Z").toEpochMilli()

    private fun minutes(count: Int): Long = count * Allowance.MINUTE_MS

    private fun period(fromMs: Long, toMs: Long, bedtime: Boolean, apps: Set<String> = setOf(game.packageName)) =
        TimePlan.Period(fromMs, toMs, bedtime, if (bedtime) emptySet() else apps)

    private fun plan(vararg periods: TimePlan.Period) = TimePlan("v1", periods.toList(), emptySet())

    private fun ahead(plan: TimePlan, nowMs: Long, offUntilMs: Long? = null): ScreenTimeChange? =
        plan.changeAhead(nowMs, offUntilMs, listOf(game), emptySet(), emptySet())

    @Test
    fun theShortestReminderReachedIsDue() {
        assertNull(Reminders.ALL.due(minutes(16)))
        assertEquals(ReminderLead.FIFTEEN, Reminders.ALL.due(minutes(15)))
        assertEquals(ReminderLead.FIFTEEN, Reminders.ALL.due(minutes(6)))
        assertEquals(ReminderLead.FIVE, Reminders.ALL.due(minutes(5)))
        assertEquals(ReminderLead.ONE, Reminders.ALL.due(minutes(1)))
        assertNull(Reminders.ALL.due(0))
    }

    @Test
    fun oneTurnedOffIsNeitherDueNorWaitedFor() {
        val without = Reminders.ALL.with(ReminderLead.FIVE, on = false)

        assertFalse(without.wants(ReminderLead.FIVE))
        assertEquals(ReminderLead.FIFTEEN, without.due(minutes(5)))
        assertEquals(start - minutes(1), without.nextMs(start, start - minutes(15)))
        assertTrue(without.with(ReminderLead.FIVE, on = true).wants(ReminderLead.FIVE))
    }

    @Test
    fun theNextReminderIsTheNearestStillAhead() {
        assertEquals(start - minutes(15), Reminders.ALL.nextMs(start, start - minutes(60)))
        assertEquals(start - minutes(5), Reminders.ALL.nextMs(start, start - minutes(15)))
        assertNull(Reminders.ALL.nextMs(start, start - minutes(1)))
    }

    @Test
    fun aShortLimitDoesNotStartItsDayWithAReminder() {
        assertNull(Reminders.ALL.due(minutes(10), totalMs = minutes(10)))
        assertEquals(ReminderLead.FIVE, Reminders.ALL.due(minutes(5), totalMs = minutes(10)))
        assertNull(Reminders.ALL.due(minutes(15), totalMs = minutes(15)))
    }

    @Test
    fun aReminderIsGivenOnce() {
        val told = RemindersTold.NONE.with(KEY, ReminderLead.FIVE)

        assertTrue(told.includes(KEY, ReminderLead.FIVE))
        assertTrue("a longer one is past", told.includes(KEY, ReminderLead.FIFTEEN))
        assertFalse(told.includes(KEY, ReminderLead.ONE))
        assertFalse(told.includes("another", ReminderLead.FIFTEEN))
    }

    @Test
    fun addedTimeBringsBackTheRemindersAheadAgain() {
        val told = RemindersTold.NONE.with(KEY, ReminderLead.ONE)

        val tenMore = told.caughtUp(KEY, minutes(10))
        assertTrue("adding time sets nothing off", tenMore.includes(KEY, ReminderLead.FIFTEEN))
        assertFalse(tenMore.includes(KEY, ReminderLead.FIVE))

        assertFalse(told.caughtUp(KEY, minutes(30)).includes(KEY, ReminderLead.FIFTEEN))
    }

    @Test
    fun timeRunningDownDoesNotCountTheNextReminderAsGiven() {
        val told = RemindersTold.NONE.with(KEY, ReminderLead.FIVE)

        assertFalse(told.caughtUp(KEY, minutes(1)).includes(KEY, ReminderLead.ONE))
        assertTrue(told.caughtUp(KEY, minutes(4)).includes(KEY, ReminderLead.FIVE))
    }

    @Test
    fun whatWasToldReadsBackWithoutAnOlderVersionsEntries() {
        val told = RemindersTold.NONE.with(KEY, ReminderLead.FIVE).with("*", ReminderLead.ONE)
        val copy = RemindersTold.from(told.toSet() + "com.example.game")

        assertTrue(copy.includes(KEY, ReminderLead.FIVE))
        assertFalse(copy.includes(KEY, ReminderLead.ONE))
        assertTrue(copy.includes("*", ReminderLead.ONE))
        assertEquals(told.toSet(), copy.toSet())
    }

    @Test
    fun bedtimeStartingIsAheadButItsEndIsNot() {
        val plan = plan(period(start, start + minutes(600), bedtime = true))

        val change = ahead(plan, start - minutes(30))
        assertEquals(ScreenTimeChange.Kind.BEDTIME_STARTS, change?.kind)
        assertEquals(start, change?.atMs)
        assertNull(ahead(plan, start))
    }

    @Test
    fun downtimeHasBothEnds() {
        val plan = plan(period(start, start + minutes(60), bedtime = false))

        assertEquals(ScreenTimeChange.Kind.DOWNTIME_STARTS, ahead(plan, start - minutes(30))?.kind)

        val end = ahead(plan, start + minutes(1))
        assertEquals(ScreenTimeChange.Kind.DOWNTIME_ENDS, end?.kind)
        assertEquals(start + minutes(60), end?.atMs)
    }

    @Test
    fun bedtimeRightAfterDowntimeIsOneChange() {
        val bedtime = start + minutes(60)
        val plan = plan(
            period(start, bedtime, bedtime = false),
            period(bedtime, bedtime + minutes(600), bedtime = true),
        )

        val change = ahead(plan, start + minutes(1))
        assertEquals(ScreenTimeChange.Kind.BEDTIME_STARTS, change?.kind)
        assertEquals(bedtime, change?.atMs)
    }

    @Test
    fun downtimeThatPausesNothingHereIsNoChange() {
        val bedtime = start + minutes(120)
        val plan = plan(
            period(start, start + minutes(60), bedtime = false, apps = setOf("com.example.notinstalled")),
            period(bedtime, bedtime + minutes(600), bedtime = true),
        )

        assertEquals(bedtime, ahead(plan, start - minutes(5))?.atMs)
        assertEquals(bedtime, ahead(plan, start + minutes(5))?.atMs)
    }

    @Test
    fun turnedOffByAParentItStartsAgainWhenThatEnds() {
        val plan = plan(period(start, start + minutes(600), bedtime = true))
        val offUntil = start + minutes(30)

        val change = ahead(plan, start - minutes(5), offUntil)
        assertEquals(ScreenTimeChange.Kind.BEDTIME_STARTS, change?.kind)
        assertEquals(offUntil, change?.atMs)

        assertNull("off until it ends", ahead(plan, start - minutes(5), start + minutes(600)))
    }

    @Test
    fun aMovedChangeIsAnotherOne() {
        val first = ahead(plan(period(start, start + minutes(600), bedtime = true)), start - minutes(5))
        val later = start + minutes(10)
        val moved = ahead(plan(period(later, start + minutes(600), bedtime = true)), start - minutes(5))

        assertFalse(first?.key == moved?.key)
    }

    @Test
    fun theDaysTotalHasAParentsExtra() {
        val day = LocalDate.parse("2026-12-14")
        val plan = LimitPlan("v1", ZoneOffset.UTC, mapOf(day to 60), mapOf(game.packageName to 10))
        val allowance = Allowance(plan, LimitShare.empty(day), day, mapOf(game.packageName to minutes(4)))

        assertEquals(minutes(60), allowance.phoneTotalMs())
        assertEquals(minutes(56), allowance.phoneLeftMs())
        assertEquals(mapOf(game.packageName to minutes(10)), allowance.appsTotalMs())
        assertEquals(mapOf(game.packageName to minutes(6)), allowance.appsLeftMs())
    }

    private companion object {
        const val KEY = "com.example.game"
    }
}
