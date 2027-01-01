package org.optigate.app.core

import java.time.LocalDate

/**
 * How much of a day's limits is left (the internal design notes,
 * "Daily and per-app limits"): the day's minutes plus a parent's extra
 * time, less the time used on this phone and on the person's other phones.
 * `ownMs` holds only the apps that count.
 */
class Allowance(
    private val plan: LimitPlan,
    private val share: LimitShare,
    private val day: LocalDate,
    private val ownMs: Map<String, Long>,
) {

    init {
        require(share.date == day) { "the share is for another day" }
    }

    /** The whole phone's time for the day with a parent's extra; null when the day has no limit. */
    fun phoneTotalMs(): Long? = plan.minutesOn(day)?.let { ms(it + share.extra.total) }

    /** Each limited app's time for the day with a parent's extra. */
    fun appsTotalMs(): Map<String, Long> = plan.apps.mapValues { (app, minutes) -> ms(minutes + share.extra.of(app)) }

    /** What is left for the whole phone, zero or less once used up; null when the day has no limit. */
    fun phoneLeftMs(): Long? = phoneTotalMs()?.let { it - ownMs.values.sum() - ms(share.others.total) }

    /** What is left in each app with its own limit. */
    fun appsLeftMs(): Map<String, Long> =
        appsTotalMs().mapValues { (app, total) -> total - (ownMs[app] ?: 0L) - ms(share.others.of(app)) }

    /** The whole phone's time is used up. */
    fun phoneUp(): Boolean = phoneLeftMs()?.let { it <= 0 } ?: false

    /** The apps whose own time is used up. */
    fun appsUp(): Set<String> = appsLeftMs().filterValues { it <= 0 }.keys

    private fun ms(minutes: Int): Long = minutes * MINUTE_MS

    companion object {
        const val MINUTE_MS = 60L * 1000L
    }
}
