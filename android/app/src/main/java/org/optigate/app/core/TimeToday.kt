package org.optigate.app.core

import java.time.LocalDate

/**
 * What the child's Today's time card shows (internal #481): for the whole phone
 * and each app with its own limit, the time left today, whether a parent
 * turned the limit off for today, and the latest request for more time.
 * Built from the same limits, share and counted minutes the phone pauses
 * by (Allowance), so the card and the pauses never disagree.
 */
class TimeToday private constructor(
    /** Any limit applies today. */
    val limited: Boolean,
    /** The phone can count screen time (usage access). */
    val counting: Boolean,
    /** The whole phone's limit, or null when today has none. */
    val phone: Limit?,
    /** Each app with its own limit, by name. */
    val apps: List<Limit>,
) {

    /** One limit: `packageName` null for the whole phone. */
    class Limit(
        val packageName: String?,
        val label: String?,
        val leftMs: Long,
        val unlimited: Boolean,
        val request: TimeRequest?,
    ) {
        val up: Boolean get() = !unlimited && leftMs <= 0

        /** Whole minutes left, rounded down, never below zero. */
        val leftMinutes: Long get() = maxOf(0L, leftMs / Allowance.MINUTE_MS)

        /** Asking makes sense unless a request already waits or the limit is off for today. */
        val canAsk: Boolean get() = !unlimited && request?.status != TimeRequest.Status.WAITING
    }

    companion object {
        /** A parent's extra time of a whole day means no limit for the rest of it (internal #454). */
        const val UNLIMITED_MINUTES = 24 * 60

        fun of(
            plan: LimitPlan,
            share: LimitShare,
            day: LocalDate,
            ownMs: Map<String, Long>,
            labels: Map<String, String>,
            counting: Boolean,
        ): TimeToday {
            val today = share.on(day)
            val allowance = Allowance(plan, today, day, ownMs)

            val phone = allowance.phoneLeftMs()?.let { left ->
                Limit(null, null, left, today.extra.total >= UNLIMITED_MINUTES, today.latest(null))
            }

            val apps = allowance.appsLeftMs().map { (app, left) ->
                Limit(app, labels[app] ?: app, left, today.extra.of(app) >= UNLIMITED_MINUTES, today.latest(app))
            }.sortedBy { it.label.orEmpty().lowercase() }

            return TimeToday(plan.limited(day), counting, phone, apps)
        }
    }
}
