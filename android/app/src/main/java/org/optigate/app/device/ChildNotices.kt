package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import org.optigate.app.R

/**
 * Tells the child why an app won't open or disappeared, and when a
 * parent approved one. Each kind of notice replaces the last one of its
 * kind, so a new phone's review shows one notice, not one per app.
 */
class ChildNotices(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    fun waiting(labels: List<String>) {
        if (labels.isNotEmpty()) {
            show(WAITING, R.plurals.notice_waiting_title, labels, R.string.notice_waiting_text)
        }
    }

    fun removed(labels: List<String>) {
        if (labels.isNotEmpty()) {
            show(REMOVED, R.plurals.notice_removed_title, labels, R.string.notice_removed_text)
        }
    }

    fun approved(labels: List<String>) {
        if (labels.isNotEmpty()) {
            show(APPROVED, R.plurals.notice_approved_title, labels, R.string.notice_approved_text)
        }
    }

    private fun show(tag: String, title: Int, labels: List<String>, text: Int) {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.notice_channel), NotificationManager.IMPORTANCE_DEFAULT),
        )

        val reason = context.getString(text)

        val notice = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_lock)
            .setContentTitle(context.resources.getQuantityString(title, labels.size, labels.first(), labels.size))
            .setContentText(reason)
            .setStyle(Notification.BigTextStyle().bigText(reason + PARAGRAPH + labels.joinToString(SEPARATOR)))
            .setAutoCancel(true)
            .build()

        manager.notify(tag, ID, notice)
    }

    private companion object {
        const val CHANNEL = "approvals"
        const val WAITING = "waiting"
        const val REMOVED = "removed"
        const val APPROVED = "approved"
        const val ID = 1
        const val SEPARATOR = ", "
        const val PARAGRAPH = "\n\n"
    }
}
