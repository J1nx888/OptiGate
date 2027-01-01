package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import org.optigate.app.MainActivity
import org.optigate.app.MessageReceiver
import org.optigate.app.R
import org.optigate.app.core.PhoneMessage

/**
 * Shows a parent's message as a notification of its own (internal #532), on a
 * channel that pops up on the screen and the lock screen and stays until
 * the child opens or dismisses it. Plain text: nothing in it opens a link.
 * Tapping it opens the app, whose Messages card keeps the recent ones.
 */
class MessageNotices(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    /** False when the child turned off the app's notifications, or this channel. */
    fun canShow(): Boolean {
        createChannel()
        val channel = manager.getNotificationChannel(CHANNEL)

        return manager.areNotificationsEnabled() && channel != null &&
            channel.importance != NotificationManager.IMPORTANCE_NONE
    }

    fun show(message: PhoneMessage) {
        createChannel()

        val notice = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_email)
            .setContentTitle(context.getString(R.string.message_title, message.sender))
            .setContentText(message.text)
            .setStyle(Notification.BigTextStyle().bigText(message.text))
            .setWhen(message.sentMs)
            .setShowWhen(true)
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setContentIntent(opening(message))
            .setDeleteIntent(dismissing(message))
            .setAutoCancel(true)
            .build()

        manager.notify(TAG, notificationId(message.id), notice)
    }

    private fun createChannel() {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.message_channel), NotificationManager.IMPORTANCE_HIGH),
        )
    }

    /** The child read them in the app: their notifications go. */
    fun cancel(ids: Collection<Long>) {
        ids.forEach { manager.cancel(TAG, notificationId(it)) }
    }

    fun clear() {
        manager.activeNotifications.filter { it.tag == TAG }.forEach { manager.cancel(TAG, it.id) }
    }

    private fun opening(message: PhoneMessage): PendingIntent =
        PendingIntent.getActivity(
            context,
            notificationId(message.id),
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

    private fun dismissing(message: PhoneMessage): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            notificationId(message.id),
            Intent(context, MessageReceiver::class.java).putExtra(MessageReceiver.MESSAGE, message.id),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

    /** One notification per message; ids wrap only after billions of messages. */
    private fun notificationId(id: Long): Int = (id % Int.MAX_VALUE).toInt()

    private companion object {
        const val CHANNEL = "messages"
        const val TAG = "message"
    }
}
