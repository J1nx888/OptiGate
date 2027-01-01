package org.optigate.app.spike

import android.app.Notification
import android.os.Bundle
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONObject

/**
 * Records what each watched chat app puts in its notifications (design
 * note 12.2 #7): which fields are filled, a short sample of the text, and
 * how many messages a conversation notification carries.
 */
class SpikeNotificationListener : NotificationListenerService() {

    override fun onListenerConnected() {
        SpikeLog.of(this).append(SpikeLog.SERVICES, JSONObject().put(EVENT, "listener connected"))
    }

    override fun onListenerDisconnected() {
        SpikeLog.of(this).append(SpikeLog.SERVICES, JSONObject().put(EVENT, "listener disconnected"))
    }

    override fun onNotificationPosted(posted: StatusBarNotification) {
        if (!WatchedApps.watched(posted.packageName)) {
            return
        }

        val notification = posted.notification

        val extras = notification.extras

        SpikeLog.of(this).append(SpikeLog.NOTIFICATIONS, describe(posted.packageName, notification, extras))
    }

    private fun describe(app: String, notification: Notification, extras: Bundle): JSONObject =
        JSONObject()
            .put("app", app)
            .put("category", notification.category.orEmpty())
            .put("visibility", notification.visibility)
            .put("groupSummary", notification.flags and Notification.FLAG_GROUP_SUMMARY != 0)
            .put("title", WatchedApps.sample(extras.getCharSequence(Notification.EXTRA_TITLE)))
            .put("text", WatchedApps.sample(extras.getCharSequence(Notification.EXTRA_TEXT)))
            .put("bigText", WatchedApps.sample(extras.getCharSequence(Notification.EXTRA_BIG_TEXT)))
            .put("conversationTitle", WatchedApps.sample(extras.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE)))
            .put("groupConversation", extras.getBoolean(Notification.EXTRA_IS_GROUP_CONVERSATION))
            .put("messages", messageCount(extras))
            .put("extrasKeys", extras.keySet().sorted().joinToString(KEY_SEPARATOR))

    @Suppress("DEPRECATION")
    private fun messageCount(extras: Bundle): Int = extras.getParcelableArray(Notification.EXTRA_MESSAGES)?.size ?: 0

    private companion object {
        const val EVENT = "event"
        const val KEY_SEPARATOR = ","
    }
}
