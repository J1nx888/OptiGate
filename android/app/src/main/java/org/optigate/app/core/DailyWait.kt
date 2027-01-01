package org.optigate.app.core

/** A day's wait from `fromMs`. A clock set back to before it ends the wait too, or it could last for years. */
class DailyWait(private val fromMs: Long) {

    fun over(nowMs: Long): Boolean = nowMs - fromMs !in 0 until DAY_MS

    private companion object {
        const val DAY_MS = 24L * 60L * 60L * 1000L
    }
}
