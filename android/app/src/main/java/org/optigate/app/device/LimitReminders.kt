package org.optigate.app.device

import java.time.LocalDate
import org.optigate.app.core.Allowance

/**
 * Reminds the child before the day's time, or an app's, runs out (internal #717).
 * Limits calls it at every count.
 */
class LimitReminders(
    private val store: LimitStore,
    private val choices: ReminderStore,
    private val notices: ReminderNotices,
) {

    /** `label` null is the whole phone. */
    private class Limit(val key: String, val label: String?, val leftMs: Long, val totalMs: Long)

    /** Gives each limit's due reminder once, again after added time; the rest of the reminders go. */
    fun show(day: LocalDate, allowance: Allowance, labels: Map<String, String>) {
        val reminders = choices.reminders()
        val before = store.told(day)
        var told = before
        val current = mutableSetOf<String>()

        for (limit in limits(allowance, labels)) {
            told = told.caughtUp(limit.key, limit.leftMs)
            val lead = reminders.due(limit.leftMs, limit.totalMs) ?: continue
            current.add(limit.key)

            if (!told.includes(limit.key, lead)) {
                told = told.with(limit.key, lead)
                notices.limit(limit.key, limit.label, limit.leftMs)
            }
        }

        if (told.toSet() != before.toSet()) {
            store.saveTold(day, told)
        }

        notices.keepLimits(current)
    }

    /** Nothing is limited, or it can't be counted. */
    fun clear() {
        notices.keepLimits(emptySet())
    }

    private fun limits(allowance: Allowance, labels: Map<String, String>): List<Limit> {
        val phoneLeft = allowance.phoneLeftMs()
        val phoneTotal = allowance.phoneTotalMs()
        val phone = if (phoneLeft != null && phoneTotal != null) {
            listOf(Limit(WHOLE_PHONE, null, phoneLeft, phoneTotal))
        } else {
            emptyList()
        }

        val totals = allowance.appsTotalMs()
        val apps = allowance.appsLeftMs()
            .filterKeys { it in labels }
            .map { (app, left) -> Limit(app, labels.getValue(app), left, totals.getValue(app)) }

        return phone + apps
    }

    private companion object {
        const val WHOLE_PHONE = "*"
    }
}
