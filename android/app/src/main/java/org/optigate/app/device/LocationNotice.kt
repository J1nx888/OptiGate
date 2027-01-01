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
 * The ongoing notice Android requires while the app takes the phone's
 * location (internal #532), so sharing is never hidden from the child.
 */
class LocationNotice(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    fun build(): Notification {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.location_channel), NotificationManager.IMPORTANCE_LOW),
        )

        val open = PendingIntent.getActivity(
            context, REQUEST, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )

        return Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentTitle(context.getString(R.string.location_notice_title))
            .setContentText(context.getString(R.string.location_notice_text))
            .setContentIntent(open)
            .setOngoing(true)
            .build()
    }

    companion object {
        const val ID = 532

        private const val CHANNEL = "location"
        private const val REQUEST = 0
    }
}
