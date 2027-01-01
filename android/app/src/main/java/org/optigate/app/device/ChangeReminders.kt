package org.optigate.app.device

import org.optigate.app.core.RemindersTold
import org.optigate.app.core.ScreenTimeChange

/**
 * Reminds the child before bedtime or downtime starts and before downtime
 * ends (internal #717). ScreenTime says which change is next each time it runs,
 * so a plan a parent changed takes its reminders along.
 */
class ChangeReminders(private val store: ReminderStore, private val notices: ReminderNotices) {

    /** Gives the reminder of `next` that is due at `nowMs`, once; without one the last goes. */
    fun show(next: ScreenTimeChange?, nowMs: Long) {
        val leftMs = next?.let { it.atMs - nowMs } ?: 0
        val lead = store.reminders().due(leftMs)

        if (next == null || lead == null) {
            notices.clearChange()
            return
        }

        if (!store.told().includes(next.key, lead)) {
            store.saveTold(RemindersTold.NONE.with(next.key, lead))
            notices.change(next, leftMs)
        }
    }

    /** When the next reminder of `next` is due, or null. */
    fun nextMs(next: ScreenTimeChange?, nowMs: Long): Long? = next?.let { store.reminders().nextMs(it.atMs, nowMs) }

    /** Management is being removed. */
    fun clear() {
        notices.clearChange()
        store.clear()
    }
}
