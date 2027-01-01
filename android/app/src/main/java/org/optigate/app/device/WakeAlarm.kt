package org.optigate.app.device

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build

/**
 * Wakes `receiver` at a set time, even while the phone sleeps, so what
 * ends then (a USB debugging window, internal #549; an emergency bypass) ends on
 * time without a report. One at a time per receiver.
 */
class WakeAlarm(private val context: Context, private val receiver: Class<out BroadcastReceiver>) {

    private val alarms = context.getSystemService(AlarmManager::class.java)

    fun at(timeMs: Long) {
        // Without the exact alarm permission Android may run it a few minutes late.
        if (exactAllowed()) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, timeMs, intent())
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, timeMs, intent())
        }
    }

    fun cancel() {
        alarms.cancel(intent())
    }

    private fun exactAllowed(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()

    private fun intent(): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            REQUEST,
            Intent(context, receiver),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    private companion object {
        const val REQUEST = 0
    }
}
