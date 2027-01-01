package org.optigate.app.core

import java.time.LocalDate
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** A parent's actions on the phone itself (PhoneOverride, Overrides). */
class OverridesTest {

    private val today = LocalDate.parse("2026-11-19")
    private val game = "com.example.game"
    private val now = 1_000_000L
    private val morning = "2026-11-19T14:05:09Z"

    private fun extra(id: String, minutes: Int, packageName: String? = null, day: LocalDate = today) =
        PhoneOverride(id, PhoneOverride.Kind.EXTRA_TIME, now, day = day, packageName = packageName, minutes = minutes)

    private fun holdEnded(id: String, since: String? = null) = PhoneOverride(id, PhoneOverride.Kind.HOLD_ENDED, now, holdSince = since)

    private fun off(id: String, untilMs: Long) = PhoneOverride(id, PhoneOverride.Kind.SCREEN_TIME_OFF, now, untilMs = untilMs)

    @Test
    fun addedTimeCountsForItsDayByApp() {
        val overrides = Overrides(listOf(extra("a", 15), extra("b", 60), extra("c", 30, game), extra("d", 10, day = today.minusDays(1))))

        val minutes = overrides.addedTo(LimitShare.empty(today)).extra

        assertEquals(75, minutes.total)
        assertEquals(30, minutes.of(game))
    }

    @Test
    fun addedTimeNeverCountsMoreThanADay() {
        val overrides = Overrides(listOf(extra("a", 1440), extra("b", 60)))

        assertEquals(1440, overrides.addedTo(LimitShare.empty(today)).extra.total)
    }

    /** The box's answer to a usage report: `extra` more minutes for the whole phone, `others` used elsewhere. */
    private fun answer(extra: Int, others: Int = 0, day: LocalDate = today) =
        LimitShare(day, LimitShare.Minutes(others, emptyMap()), LimitShare.Minutes(extra, emptyMap()), emptyList())

    private fun counted(overrides: Overrides, share: LimitShare): Int = overrides.addedTo(share).extra.total

    @Test
    fun sentTimeStillCountsUntilTheBoxCountsIt() {
        val before = answer(extra = 10)
        val added = Overrides(listOf(extra("a", 15)))
        assertEquals(25, counted(added, before))

        val sending = added.trying(setOf("a"))
        assertEquals(25, counted(sending, before))

        // The box has it, but its last answer doesn't count it.
        val sent = sending.confirmed(setOf("a"), now)
        assertEquals(25, counted(sent, before))

        val share = sent.shareFrom(answer(extra = 25), before)
        assertEquals(25, counted(sent, share))

        val settled = sent.settled(share, now)
        assertEquals(25, counted(settled, share))
        assertTrue(settled.all.isEmpty())
    }

    @Test
    fun timeWhoseConfirmationWasLostCountsOnce() {
        val before = answer(extra = 10)
        val sending = Overrides(listOf(extra("a", 15))).trying(setOf("a"))

        // The box took it and said so, but the answer never came: its next one counts the time already.
        val unsure = sending.shareFrom(answer(extra = 25, others = 40), before)
        assertEquals(25, counted(sending, unsure))
        assertEquals("the rest of the answer is taken", 40, unsure.others.total)
        assertEquals(1, sending.settled(unsure, now).all.size)

        val sent = sending.confirmed(setOf("a"), now)
        val share = sent.shareFrom(answer(extra = 25), unsure)
        assertEquals(25, counted(sent.settled(share, now), share))
    }

    @Test
    fun timeTheBoxNeverGotCountsOnceToo() {
        val before = answer(extra = 10)
        val sending = Overrides(listOf(extra("a", 15))).trying(setOf("a"))

        assertEquals(25, counted(sending, sending.shareFrom(answer(extra = 10), before)))
    }

    @Test
    fun timeAddedDuringACheckInCountsBesideTheAnswer() {
        val added = Overrides(listOf(extra("a", 15)))
        val share = added.shareFrom(answer(extra = 10), LimitShare.empty(today))

        assertEquals(25, counted(added.settled(share, now), share))
    }

    @Test
    fun anUnconfirmedYesterdayDoesntHoldBackToday() {
        val yesterday = Overrides(listOf(extra("a", 15, day = today.minusDays(1)))).trying(setOf("a"))

        assertEquals(30, yesterday.shareFrom(answer(extra = 30), LimitShare.empty(today)).extra.total)
        assertEquals("still to be sent", 1, yesterday.settled(answer(extra = 30), now).all.size)
        assertTrue(yesterday.confirmed(setOf("a"), now).settled(answer(extra = 30), now).all.isEmpty())
    }

    @Test
    fun aKeptShareStillNamesWhatItCounts() {
        val share = LimitShare.from(answer(extra = 25).counting(setOf("a")).toJson())
            .withRequest(TimeRequest(1, null, TimeRequest.Status.WAITING, null))

        assertEquals(setOf("a"), share.counted)
        assertEquals(emptySet<String>(), LimitShare.from(JSONObject(answer(extra = 0).toJson().toString()).apply { remove("counted") }).counted)
    }

    @Test
    fun anEndedHoldStaysOffUntilTheBoxsPolicyAnswers() {
        val ended = Overrides(listOf(holdEnded("h", since = morning)))
        assertTrue(ended.holdEnded(morning))
        assertTrue("the policy was on its way when a parent ended it", ended.policyHeard().holdEnded(morning))

        // The box has it, but the policy kept on the phone is from before.
        val sent = ended.confirmed(setOf("h"), now)
        assertTrue(sent.holdEnded(morning))
        assertTrue(sent.unsent().isEmpty())
        assertTrue(sent.policyHeard().all.isEmpty())
    }

    @Test
    fun aNewerHoldCountsBeforeTheEndedOneReachedTheBox() {
        val ended = Overrides(listOf(holdEnded("h", since = morning)))

        assertFalse(ended.holdEnded("2026-11-19T18:30:00Z"))
    }

    @Test
    fun withoutNamesAnEndedHoldKeepsAnyOffUntilTheBoxAnswers() {
        assertTrue(Overrides(listOf(holdEnded("h"))).holdEnded(null))
        assertTrue("the box was updated meanwhile", Overrides(listOf(holdEnded("h"))).holdEnded(morning))
        assertFalse(Overrides(listOf(holdEnded("h"))).confirmed(setOf("h"), now).policyHeard().holdEnded(null))
    }

    @Test
    fun anEndedHoldIsSentWithTheBoxsNameForIt() {
        val kept = PhoneOverride.from(JSONObject(holdEnded("h", since = morning).asTried().toJson().toString()))

        assertEquals(morning, kept.body().getString("hold_since"))
        assertTrue(holdEnded("h").body().isNull("hold_since"))
    }

    @Test
    fun bedtimeOffLastsAfterItsSentUntilAFreshPlan() {
        val overrides = Overrides(listOf(off("o", now + 1000))).confirmed(setOf("o"), now)

        assertEquals(now + 1000, overrides.screenTimeOffUntil(now))
        assertNull(overrides.screenTimeOffUntil(now + 1000))
        assertTrue(overrides.settled(LimitShare.empty(today), now + 2000).all.isEmpty())
    }

    @Test
    fun aFreshPlanReplacesBedtimeOffTheBoxHas() {
        val overrides = Overrides(listOf(off("sent", now + 1000), off("unsent", now + 500))).confirmed(setOf("sent"), now)

        val refreshed = overrides.planRefreshed(now)

        assertEquals(listOf("unsent"), refreshed.all.map { it.id })
        assertEquals(now + 500, refreshed.screenTimeOffUntil(now))
    }

    @Test
    fun onlyUnsentOnesAreSent() {
        val overrides = Overrides(listOf(extra("a", 15), holdEnded("h"))).confirmed(setOf("a"), now)

        assertEquals(listOf("h"), overrides.unsent().map { it.id })
    }

    @Test
    fun anOverrideRoundTripsThroughWhatThePhoneKeeps() {
        val kept = PhoneOverride.from(extra("a", 30, game).asSent().toJson())

        assertEquals("a", kept.id)
        assertEquals(game, kept.packageName)
        assertEquals(30, kept.minutes)
        assertEquals(today, kept.day)
        assertTrue(kept.sent)
        assertTrue(kept.tried)
        assertFalse(kept.body().has("tried"))
        assertFalse(kept.body().has("sent"))
    }

    @Test
    fun oneKeptOverrideThatCantBeReadLosesNoOther() {
        val kept = Overrides(listOf(extra("a", 15), extra("b", 30), holdEnded("h"))).toJson()
        kept.getJSONObject(1).put("kind", "wipe")

        assertEquals(listOf("a", "h"), Overrides.from(kept).all.map { it.id })
        assertEquals(listOf("a"), Overrides.from(JSONArray(listOf(extra("a", 15).toJson(), "?"))).all.map { it.id })
    }

    @Test
    fun anOverrideMustMakeSense() {
        assertThrows(IllegalArgumentException::class.java) { extra("a", 0) }
        assertThrows(IllegalArgumentException::class.java) { extra("a", 1441) }
        assertThrows(IllegalArgumentException::class.java) { off("o", now) }
        val badDay = extra("a", 30).toJson().put("day", "2026-13-40")
        assertThrows(IllegalArgumentException::class.java) { PhoneOverride.from(badDay) }
    }

    @Test
    fun theBoxsShareGainsThePhonesMinutes() {
        val share = Overrides(listOf(extra("a", 15, game))).addedTo(LimitShare.empty(today))

        assertEquals(15, share.extra.of(game))
    }
}
