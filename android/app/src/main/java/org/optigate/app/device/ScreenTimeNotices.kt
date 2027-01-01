package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.text.format.DateUtils
import org.optigate.app.R
import org.optigate.app.core.TimePlan

/**
 * Tells the child while bedtime or downtime is on, and until when. The
 * notice stays for the whole period and goes when it ends.
 */
class ScreenTimeNotices(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    /**
     * `period` null, or downtime pausing nothing on this phone, clears the
     * notice. `workingLabels` is set while only some apps work (internal #718):
     * the notice names those, not the many paused.
     */
    fun show(period: TimePlan.Period?, pausedLabels: List<String>, workingLabels: List<String>?, nowMs: Long) {
        when {
            period == null -> clear()
            period.bedtime -> post(context.getString(R.string.bedtime_title, until(period, nowMs)),
                context.getString(R.string.bedtime_text))
            pausedLabels.isEmpty() -> clear()
            workingLabels != null -> post(context.getString(R.string.downtime_title, until(period, nowMs)), only(workingLabels))
            else -> post(context.getString(R.string.downtime_title, until(period, nowMs)),
                context.getString(R.string.downtime_text, pausedLabels.joinToString(SEPARATOR)))
        }
    }

    fun clear() {
        manager.cancel(TAG, ID)
    }

    private fun post(title: String, text: String) {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.screen_time_channel), NotificationManager.IMPORTANCE_LOW),
        )

        val notice = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build()

        manager.notify(TAG, ID, notice)
    }

    private fun only(workingLabels: List<String>): String =
        if (workingLabels.isEmpty()) {
            context.getString(R.string.downtime_calls_text)
        } else {
            context.getString(R.string.downtime_only_text, workingLabels.joinToString(SEPARATOR))
        }

    /** The end's time, with the day when it isn't within a day. */
    private fun until(period: TimePlan.Period, nowMs: Long): String {
        val flags = if (period.endMs - nowMs < DateUtils.DAY_IN_MILLIS) {
            DateUtils.FORMAT_SHOW_TIME
        } else {
            DateUtils.FORMAT_SHOW_TIME or DateUtils.FORMAT_SHOW_WEEKDAY or DateUtils.FORMAT_SHOW_DATE
        }

        return DateUtils.formatDateTime(context, period.endMs, flags)
    }

    private companion object {
        const val CHANNEL = "screen_time"
        const val TAG = "screen_time"
        const val ID = 1
        const val SEPARATOR = ", "
    }
}
