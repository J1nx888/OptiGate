package org.optigate.app.core

import java.time.LocalDate
import org.json.JSONArray
import org.json.JSONException

/**
 * The parent's actions on the phone that still count (PhoneOverride), and
 * what they mean for the rest of the app:
 *
 * - **Added time** counts on the phone until the share kept from the box
 *   counts it (`shareFrom`), which names it, so it counts exactly once at
 *   every step (internal #819).
 * - **An ended pause or lock** keeps that one off until the box's policy
 *   answers for it (`policyHeard`). It names the one it ended (internal #819), so
 *   a newer one set on the dashboard counts at once. A box that gives no
 *   names keeps every hold off until then.
 * - **Bedtime or downtime off** lasts on the phone until the box has it
 *   and a fresh plan came (`planRefreshed`): the box's plan then leaves
 *   that time out itself, and a parent can end it early on the dashboard.
 */
class Overrides(val all: List<PhoneOverride>) {

    /** The box's share with the minutes added on the phone that it doesn't count yet. */
    fun addedTo(share: LimitShare): LimitShare = share.withExtra(extraBeside(share))

    /**
     * What to keep of the box's fresh `answer`, given the share `kept` until
     * now: its extra time holds the added time the box confirmed. While the
     * box may have one it never confirmed, its answer doesn't tell whether
     * that one is in it, so the extra time stays as it was.
     */
    fun shareFrom(answer: LimitShare, kept: LimitShare): LimitShare {
        val added = added(answer.date)

        return if (added.any { it.tried && !it.sent }) {
            answer.withExtraOf(kept.on(answer.date))
        } else {
            answer.counting(added.filter { it.sent }.map { it.id }.toSet())
        }
    }

    private fun extraBeside(share: LimitShare): LimitShare.Minutes {
        val pending = added(share.date).filter { it.id !in share.counted }
        val total = pending.filter { it.packageName == null }.sumOf { it.minutes ?: 0 }
        val apps = pending.filter { it.packageName != null }
            .groupBy { it.packageName!! }
            .mapValues { (_, items) -> items.sumOf { it.minutes ?: 0 } }

        return LimitShare.Minutes(minOf(total, TimeToday.UNLIMITED_MINUTES), apps.mapValues { minOf(it.value, TimeToday.UNLIMITED_MINUTES) })
    }

    private fun added(day: LocalDate): List<PhoneOverride> = all.filter { it.kind == PhoneOverride.Kind.EXTRA_TIME && it.day == day }

    /** A parent ended the pause or lock here that the box's last policy names `since`. */
    fun holdEnded(since: String?): Boolean =
        all.any { it.kind == PhoneOverride.Kind.HOLD_ENDED && (it.holdSince == null || since == null || it.holdSince == since) }

    /** Until when bedtime and downtime are off at `nowMs`, or null when they aren't. */
    fun screenTimeOffUntil(nowMs: Long): Long? =
        all.filter { it.kind == PhoneOverride.Kind.SCREEN_TIME_OFF && (it.untilMs ?: 0) > nowMs }
            .maxOfOrNull { it.untilMs!! }

    fun unsent(): List<PhoneOverride> = all.filter { !it.sent }

    fun with(override: PhoneOverride): Overrides = Overrides(all + override)

    /** `ids` are about to go to the box. */
    fun trying(ids: Set<String>): Overrides = Overrides(all.map { if (it.id in ids) it.asTried() else it })

    /** After the box confirmed `ids`: lapsed bedtime-off is done with; the rest stays, sent, until the box's answer holds it. */
    fun confirmed(ids: Set<String>, nowMs: Long): Overrides =
        Overrides(all.map { if (it.id in ids) it.asSent() else it }).withoutLapsed(nowMs)

    /** The box answered with its policy: whether a pause or lock ended here is still on is in it. */
    fun policyHeard(): Overrides = Overrides(all.filterNot { it.kind == PhoneOverride.Kind.HOLD_ENDED && it.sent })

    /** A fresh plan from the box leaves out the bedtime and downtime off it has. */
    fun planRefreshed(nowMs: Long): Overrides =
        Overrides(all.filterNot { it.kind == PhoneOverride.Kind.SCREEN_TIME_OFF && it.sent }).withoutLapsed(nowMs)

    /** Once `share` is kept: the added time it counts is done with, and so is what the box has of an earlier day. */
    fun settled(share: LimitShare, nowMs: Long): Overrides =
        Overrides(all.filterNot { it.id in share.counted || it.sent && it.day != null && it.day < share.date }).withoutLapsed(nowMs)

    private fun withoutLapsed(nowMs: Long): Overrides =
        Overrides(all.filterNot { it.kind == PhoneOverride.Kind.SCREEN_TIME_OFF && it.sent && (it.untilMs ?: 0) <= nowMs })

    fun toJson(): JSONArray = JSONArray(all.map { it.toJson() })

    companion object {
        val NONE = Overrides(emptyList())

        /** The most the box acts on in one request. */
        const val MAX_PER_REQUEST = 100

        /** What the phone kept; one that can't be read is left out, and the others still count. */
        fun from(array: JSONArray): Overrides = Overrides((0 until array.length()).mapNotNull { readable(array, it) })

        private fun readable(array: JSONArray, index: Int): PhoneOverride? =
            try {
                PhoneOverride.from(array.getJSONObject(index))
            } catch (e: JSONException) {
                null
            } catch (e: IllegalArgumentException) {
                null
            }
    }
}
