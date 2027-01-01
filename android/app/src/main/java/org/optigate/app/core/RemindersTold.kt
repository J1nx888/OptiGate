package org.optigate.app.core

/**
 * The shortest reminder already given for each change or limit, by key, so
 * none is given twice: not on the next count, after a restart, or when the
 * child turns one off.
 */
class RemindersTold(private val minutes: Map<String, Int>) {

    fun includes(key: String, lead: ReminderLead): Boolean = minutes[key]?.let { it <= lead.minutes } ?: false

    fun with(key: String, lead: ReminderLead): RemindersTold = RemindersTold(minutes + (key to lead.minutes))

    /**
     * Added time puts `leftMs` back above a reminder already given: it is
     * given again when its time comes. The one just above `leftMs` is not,
     * or adding time would itself set it off.
     */
    fun caughtUp(key: String, leftMs: Long): RemindersTold {
        val given = minutes[key] ?: return this
        val passed = ReminderLead.values().filter { it.ms >= leftMs }.minOfOrNull { it.minutes }

        return when {
            passed == null -> RemindersTold(minutes - key)
            passed > given -> RemindersTold(minutes + (key to passed))
            else -> this
        }
    }

    fun toSet(): Set<String> = minutes.map { (key, given) -> "$given$SEPARATOR$key" }.toSet()

    companion object {
        val NONE = RemindersTold(emptyMap())

        private const val SEPARATOR = ":"

        /** Leaves out what it can't read, such as the one daily warning an older version kept. */
        fun from(entries: Set<String>): RemindersTold =
            RemindersTold(
                entries.mapNotNull { entry ->
                    entry.substringBefore(SEPARATOR, "").toIntOrNull()?.let { entry.substringAfter(SEPARATOR) to it }
                }.toMap()
            )
    }
}
