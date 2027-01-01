package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import org.optigate.app.MainActivity
import org.optigate.app.R

/**
 * The quiet ongoing notice Android requires while the app keeps its
 * connection to the box open (internal #532).
 */
class ChannelNotice(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    fun build(): Notification {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.channel_channel), NotificationManager.IMPORTANCE_MIN),
        )

        val open = PendingIntent.getActivity(
            context, REQUEST, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )

        return Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
            .setContentTitle(context.getString(R.string.channel_notice_title))
            .setContentText(context.getString(R.string.channel_notice_text))
            .setContentIntent(open)
            .setOngoing(true)
            .build()
    }

    companion object {
        const val ID = 5320

        private const val CHANNEL = "box_connection"
        private const val REQUEST = 0
    }
}
