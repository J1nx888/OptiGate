package org.optigate.app.core

import java.util.concurrent.TimeUnit

/**
 * The 60-day setup scan's reach (internal #534 slice 3e, design note 13): what
 * was on the phone when scanning was turned on, if its date taken or added
 * is within 60 days of then. Either date: a phone set up from an older one
 * has every photo "added" that day, and a saved picture has no date taken.
 */
class SetupWindow(val fromMs: Long) {

    init {
        require(fromMs >= 0) { "a window starts at a time" }
    }

    /** The later of a file's dates, when it's within reach; null otherwise. */
    fun dated(takenMs: Long?, addedMs: Long): Long? {
        val latest = maxOf(takenMs ?: addedMs, addedMs)

        return latest.takeIf { it >= fromMs }
    }

    companion object {
        const val DAYS = 60L

        fun endingAt(nowMs: Long): SetupWindow = SetupWindow(maxOf(0L, nowMs - TimeUnit.DAYS.toMillis(DAYS)))
    }
}
