package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import org.optigate.app.R
import org.optigate.app.core.Hold

/** Tells the child, for as long as it lasts, that a parent paused or locked the phone. */
class HoldNotices(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    /** `hold` null clears the notice. */
    fun show(hold: Hold?) {
        when (hold) {
            null -> clear()
            Hold.PAUSE -> post(R.string.hold_pause_title, R.string.hold_pause_text)
            Hold.LOCK -> post(R.string.hold_lock_title, R.string.hold_lock_text)
        }
    }

    fun clear() {
        manager.cancel(TAG, ID)
    }

    private fun post(title: Int, text: Int) {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.hold_channel), NotificationManager.IMPORTANCE_DEFAULT),
        )

        val body = context.getString(text)

        val notice = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_lock)
            .setContentTitle(context.getString(title))
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build()

        manager.notify(TAG, ID, notice)
    }

    private companion object {
        const val CHANNEL = "parent_hold"
        const val TAG = "parent_hold"
        const val ID = 1
    }
}
