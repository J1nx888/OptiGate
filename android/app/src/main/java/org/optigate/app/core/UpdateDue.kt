package org.optigate.app.core

/**
 * When the app asks the box for its release: on the first report, when the
 * box's policy names a newer version not yet tried, on a full check-in, and
 * otherwise once a day. A version that failed waits for the next day, so a
 * bad download isn't fetched on every report.
 */
class UpdateDue(private val installedVersion: Long) {

    private var wait: DailyWait? = null

    private var triedVersion = NONE

    init {
        require(installedVersion > 0) { "the installed version must be positive" }
    }

    /** True when a check is due; the check then counts as made. */
    fun claim(nowMs: Long, offeredVersion: Long?, full: Boolean): Boolean {
        val daily = wait?.over(nowMs) ?: true
        val offered = offeredVersion != null && offeredVersion > installedVersion && offeredVersion != triedVersion

        if (!full && !daily && !offered) {
            return false
        }

        waitFrom(nowMs)

        if (offeredVersion != null) {
            triedVersion = offeredVersion
        }

        return true
    }

    /** The next daily check is a day after `atMs`: the offer was tried then, before the app started again. */
    fun waitFrom(atMs: Long) {
        wait = DailyWait(atMs)
    }

    private companion object {
        const val NONE = -1L
    }
}
