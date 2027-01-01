package org.optigate.app.device

import org.optigate.app.core.Hold
import org.optigate.app.core.TimeToday

/**
 * What a parent can change on the phone itself right now (Parent options,
 * "Right now"): the pause or lock in force, single-app mode, the bedtime
 * or downtime in force and when it ends, and the limits that apply today.
 */
class RightNow(
    val hold: Hold?,
    /** The bedtime or downtime in force, or null. */
    val period: Period?,
    /** Bedtime and downtime are off until then, or null. */
    val screenTimeOffUntilMs: Long?,
    val time: TimeToday,
    /** The app single-app mode pins the phone to (internal #716), or null. */
    val singleApp: String? = null,
) {

    class Period(val bedtime: Boolean, val endMs: Long)
}
