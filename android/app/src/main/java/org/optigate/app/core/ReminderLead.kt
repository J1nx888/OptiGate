package org.optigate.app.core

/** How long before a change, or before time runs out, the child is reminded (internal #717). */
enum class ReminderLead(val minutes: Int) {
    FIFTEEN(15),
    FIVE(5),
    ONE(1);

    val ms: Long get() = minutes * Allowance.MINUTE_MS
}
