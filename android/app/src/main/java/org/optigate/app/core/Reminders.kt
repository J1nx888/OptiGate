package org.optigate.app.core

/**
 * Which reminders the child wants (internal #717): all three until the child
 * turns one off in the app. They only inform; nothing waits for them.
 */
class Reminders(private val off: Set<ReminderLead>) {

    fun wants(lead: ReminderLead): Boolean = lead !in off

    fun with(lead: ReminderLead, on: Boolean): Reminders = Reminders(if (on) off - lead else off + lead)

    /**
     * The reminder `leftMs` calls for, or null. A limit of `totalMs` gets
     * only the reminders shorter than it, so a 10-minute limit doesn't
     * start its day with one.
     */
    fun due(leftMs: Long, totalMs: Long = Long.MAX_VALUE): ReminderLead? =
        wanted()
            .filter { it.ms < totalMs && leftMs in 1..it.ms }
            .minByOrNull { it.ms }

    /** When the next reminder of a change at `atMs` is due after `nowMs`, or null when none is left. */
    fun nextMs(atMs: Long, nowMs: Long): Long? =
        wanted()
            .map { atMs - it.ms }
            .filter { it > nowMs }
            .minOrNull()

    private fun wanted(): List<ReminderLead> = ReminderLead.values().filter { wants(it) }

    companion object {
        val ALL = Reminders(emptySet())
    }
}
