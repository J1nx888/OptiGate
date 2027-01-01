package org.optigate.app.device

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import org.optigate.app.ScreenTimeReceiver

/**
 * Wakes the app when the next bedtime or downtime period starts or ends,
 * even while the phone sleeps, so it begins on time without a report.
 * One alarm at a time: setting it again replaces it.
 */
class ScreenTimeAlarm(private val context: Context) {

    private val alarms = context.getSystemService(AlarmManager::class.java)

    fun at(timeMs: Long?) {
        if (timeMs == null) {
            cancel()
            return
        }

        // Without the exact alarm permission Android may run it a few minutes late; the next report catches up.
        if (exactAllowed()) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, timeMs, intent())
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, timeMs, intent())
        }
    }

    fun cancel() {
        alarms.cancel(intent())
    }

    /** Before Android 12 every app may set exact alarms. */
    private fun exactAllowed(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()

    private fun intent(): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            REQUEST,
            Intent(context, ScreenTimeReceiver::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    private companion object {
        const val REQUEST = 0
    }
}
