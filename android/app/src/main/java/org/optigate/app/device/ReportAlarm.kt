package org.optigate.app.device

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import org.optigate.app.ReportReceiver

/**
 * Wakes the app for its next report five minutes after the last one, even
 * while the phone sleeps; a timer alone stops when the CPU does. One alarm
 * at a time: setting it again replaces it. Android may still space these
 * alarms out in deep sleep.
 */
class ReportAlarm(private val context: Context) {

    private val alarms = context.getSystemService(AlarmManager::class.java)

    fun next() {
        val atMs = SystemClock.elapsedRealtime() + INTERVAL_MS

        if (exactAllowed()) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, atMs, intent())
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, atMs, intent())
        }
    }

    /** Before Android 12 every app may set exact alarms. */
    private fun exactAllowed(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()

    private fun intent(): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            REQUEST,
            Intent(context, ReportReceiver::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    private companion object {
        const val REQUEST = 0
        const val INTERVAL_MS = 5L * 60L * 1000L
    }
}
