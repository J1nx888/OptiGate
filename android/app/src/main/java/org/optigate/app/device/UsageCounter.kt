package org.optigate.app.device

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.os.UserManager
import android.app.usage.UsageStatsManager
import android.content.Context
import android.os.Process
import org.optigate.app.core.ForegroundTime

/**
 * Counts the time apps are open from Android's usage events, which the
 * phone keeps offline too. Needs usage access, granted over USB at setup
 * (android/README.md); anyone holding the phone can turn it off.
 */
class UsageCounter(private val context: Context) {

    private val stats = context.getSystemService(UsageStatsManager::class.java)

    private val ops = context.getSystemService(AppOpsManager::class.java)

    /** Android keeps usage stats locked until the first unlock after a restart (internal #513). */
    fun readable(): Boolean = context.getSystemService(UserManager::class.java).isUserUnlocked

    fun allowed(): Boolean =
        ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName) ==
            AppOpsManager.MODE_ALLOWED

    /** Milliseconds each app was open from `startMs` to `endMs`. */
    fun foregroundMs(startMs: Long, endMs: Long): Map<String, Long> {
        // An app opened shortly before the start is still open at it.
        val events = stats.queryEvents(startMs - LOOKBACK_MS, endMs)

        val read = sequence {
            while (events.hasNextEvent()) {
                val event = UsageEvents.Event()
                events.getNextEvent(event)
                yield(event)
            }
        }

        val counted = read.mapNotNull { event ->
            kind(event.eventType)?.let { ForegroundTime.Event(it, event.packageName, event.className.orEmpty(), event.timeStamp) }
        }

        return ForegroundTime(startMs, endMs).of(counted.toList())
    }

    private fun kind(type: Int): ForegroundTime.Event.Kind? =
        when (type) {
            UsageEvents.Event.ACTIVITY_RESUMED -> ForegroundTime.Event.Kind.OPENED
            UsageEvents.Event.ACTIVITY_PAUSED, UsageEvents.Event.ACTIVITY_STOPPED -> ForegroundTime.Event.Kind.CLOSED
            UsageEvents.Event.SCREEN_NON_INTERACTIVE, UsageEvents.Event.DEVICE_SHUTDOWN -> ForegroundTime.Event.Kind.SCREEN_OFF
            else -> null
        }

    private companion object {
        const val LOOKBACK_MS = 3L * 60L * 60L * 1000L
    }
}
