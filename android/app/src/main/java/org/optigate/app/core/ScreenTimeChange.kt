package org.optigate.app.core

/** A coming change of bedtime or downtime the child is reminded of (internal #717). */
class ScreenTimeChange private constructor(val atMs: Long, val kind: Kind) {

    enum class Kind { BEDTIME_STARTS, DOWNTIME_STARTS, DOWNTIME_ENDS }

    /** What holds at a moment, as the child feels it. */
    enum class Phase { FREE, DOWNTIME, BEDTIME }

    /** The same change at another time is another change: its reminders start over. */
    val key: String get() = "$kind@$atMs"

    companion object {
        /**
         * The change from `before` to `after` at `atMs`, or null when nothing
         * changes. The end of bedtime is none either: the child may be
         * asleep (owner, 2026-12-14).
         */
        fun between(before: Phase, after: Phase, atMs: Long): ScreenTimeChange? =
            when {
                before == after || before == Phase.BEDTIME -> null
                after == Phase.BEDTIME -> ScreenTimeChange(atMs, Kind.BEDTIME_STARTS)
                after == Phase.DOWNTIME -> ScreenTimeChange(atMs, Kind.DOWNTIME_STARTS)
                else -> ScreenTimeChange(atMs, Kind.DOWNTIME_ENDS)
            }
    }
}
