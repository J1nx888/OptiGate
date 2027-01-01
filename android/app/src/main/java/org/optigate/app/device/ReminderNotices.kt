package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.text.format.DateUtils
import org.optigate.app.R
import org.optigate.app.core.Allowance
import org.optigate.app.core.ScreenTimeChange

/**
 * Shows the child's reminders with a sound (internal #717): one for the next
 * bedtime or downtime change, and one for each limit, keyed by the app's
 * package. Each replaces the last of its kind.
 */
class ReminderNotices(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    /** Goes by itself at the change, when the bedtime or downtime notice takes over. */
    fun change(change: ScreenTimeChange, leftMs: Long) {
        val minutes = minutes(leftMs)
        val time = DateUtils.formatDateTime(context, change.atMs, DateUtils.FORMAT_SHOW_TIME)

        val (title, text) = when (change.kind) {
            ScreenTimeChange.Kind.BEDTIME_STARTS -> R.plurals.reminder_bedtime to R.string.reminder_bedtime_text
            ScreenTimeChange.Kind.DOWNTIME_STARTS -> R.plurals.reminder_downtime to R.string.reminder_downtime_text
            ScreenTimeChange.Kind.DOWNTIME_ENDS -> R.plurals.reminder_downtime_ends to R.string.reminder_downtime_ends_text
        }

        post(CHANGE, context.resources.getQuantityString(title, minutes, minutes), context.getString(text, time), leftMs)
    }

    fun clearChange() {
        manager.cancel(CHANGE, ID)
    }

    /** `left` of a limit remains; `label` null is the whole phone. */
    fun limit(key: String, label: String?, leftMs: Long) {
        val minutes = minutes(leftMs)
        val title = if (label == null) {
            context.resources.getQuantityString(R.plurals.limit_warning_phone, minutes, minutes)
        } else {
            context.resources.getQuantityString(R.plurals.limit_warning_app, minutes, label, minutes)
        }

        post(LIMIT + key, title, context.getString(R.string.limit_warning_text), timeoutMs = null)
    }

    /** Leaves only the limit reminders of `keys`. */
    fun keepLimits(keys: Set<String>) {
        val keep = keys.map { LIMIT + it }.toSet()

        manager.activeNotifications
            .map { it.tag.orEmpty() }
            .filter { it.startsWith(LIMIT) && it !in keep }
            .forEach { manager.cancel(it, ID) }
    }

    /**
     * The phone's settings keep the reminders from showing or making a
     * sound. A managed phone locks them on (seen on Android 15), but their
     * sound can still be set to None.
     */
    fun silenced(): Boolean {
        val channel = channel()

        return !manager.areNotificationsEnabled() ||
            channel.importance < NotificationManager.IMPORTANCE_DEFAULT ||
            channel.sound == null
    }

    private fun post(tag: String, title: String, text: String, timeoutMs: Long?) {
        val builder = Notification.Builder(context, channel().id)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setAutoCancel(true)

        timeoutMs?.let { builder.setTimeoutAfter(it) }

        manager.notify(tag, ID, builder.build())
    }

    /** As the phone has it: once made, its sound and importance are the phone's settings. */
    private fun channel(): NotificationChannel {
        val wanted = NotificationChannel(
            CHANNEL, context.getString(R.string.reminder_channel), NotificationManager.IMPORTANCE_HIGH,
        )
        manager.createNotificationChannel(wanted)

        return manager.getNotificationChannel(CHANNEL) ?: wanted
    }

    /** Rounded up: the last part of a minute is still "1 minute". */
    private fun minutes(leftMs: Long): Int = ((leftMs + Allowance.MINUTE_MS - 1) / Allowance.MINUTE_MS).toInt()

    private companion object {
        const val CHANNEL = "reminders"
        const val CHANGE = "reminder_change"
        const val LIMIT = "reminder_limit:"
        const val ID = 1
    }
}
