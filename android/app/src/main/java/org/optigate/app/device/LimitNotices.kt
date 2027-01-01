package org.optigate.app.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.graphics.drawable.Icon
import org.optigate.app.LimitReceiver
import org.optigate.app.R
import org.optigate.app.core.LimitPlan
import org.optigate.app.core.TimeRequest

/**
 * Tells the child about daily limits: a notice while one is used up with
 * "Ask for more time" and the answer so far, and a parent's grant. The whole phone's notice and each
 * app's are separate, keyed by the app's package.
 */
class LimitNotices(private val context: Context) {

    private val manager = context.getSystemService(NotificationManager::class.java)

    /** A used-up limit: the whole phone when `packageName` is null. */
    class Up(val packageName: String?, val label: String?, val latest: TimeRequest?)

    /** Shows exactly the used-up limits in `up`; the rest of the up notices go. */
    fun showUp(up: List<Up>) {
        val keep = up.map { tag(UP, it.packageName) }.toSet()

        up.forEach { post(tag(UP, it.packageName), upTitle(it), upText(it), ongoing = true, ask = it.packageName ?: WHOLE) }
        cancelAll(UP, keep)
    }

    fun granted(request: TimeRequest, label: String?) {
        val minutes = request.minutes ?: return
        // A whole day is how the box says no limit for the rest of today (internal #454).
        val unlimited = minutes >= LimitPlan.MAX_MINUTES
        val title = when {
            unlimited && label == null -> context.getString(R.string.limit_unlimited_phone)
            unlimited -> context.getString(R.string.limit_unlimited_app, label)
            label == null -> context.resources.getQuantityString(R.plurals.limit_granted_phone, minutes, minutes)
            else -> context.resources.getQuantityString(R.plurals.limit_granted_app, minutes, minutes, label)
        }

        post(tag(GRANTED, request.packageName), title, context.getString(R.string.limit_granted_text), ongoing = false)
    }

    /** Usage access is off: the phone acts as if the day's time is used up. */
    fun noAccess() {
        cancelAll(UP, emptySet())
        post(NO_ACCESS, context.getString(R.string.limit_no_access_title), context.getString(R.string.limit_no_access_text), ongoing = true)
    }

    fun clear() {
        cancelAll(PREFIX, emptySet())
    }

    /** Clears the no-access notice once usage access is back. */
    fun accessBack() {
        manager.cancel(NO_ACCESS, ID)
    }

    private fun upTitle(up: Up): String =
        if (up.label == null) {
            context.getString(R.string.limit_up_phone)
        } else {
            context.getString(R.string.limit_up_app, up.label)
        }

    private fun upText(up: Up): String {
        val paused = context.getString(if (up.label == null) R.string.limit_up_phone_text else R.string.limit_up_app_text)
        val answer = when (up.latest?.status) {
            TimeRequest.Status.WAITING -> context.getString(R.string.limit_waiting)
            TimeRequest.Status.DECLINED -> context.getString(R.string.limit_declined)
            else -> null
        }

        return listOfNotNull(paused, answer).joinToString(SPACE)
    }

    /** `ask` adds "Ask for more time" for that app, or for the whole phone. */
    private fun post(tag: String, title: String, text: String, ongoing: Boolean, ask: String? = null) {
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.limit_channel), NotificationManager.IMPORTANCE_DEFAULT),
        )

        val builder = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setOngoing(ongoing)
            .setAutoCancel(!ongoing)
            .setOnlyAlertOnce(true)

        if (ask != null) {
            val icon = Icon.createWithResource(context, android.R.drawable.ic_lock_idle_alarm)
            builder.addAction(Notification.Action.Builder(icon, context.getString(R.string.limit_ask), askIntent(ask)).build())
        }

        manager.notify(tag, ID, builder.build())
    }

    private fun askIntent(ask: String): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            REQUEST,
            LimitReceiver.intent(context, ask.takeIf { it != WHOLE }),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    /** Cancels this app's notices whose tag starts with `prefix`, except `keep`. */
    private fun cancelAll(prefix: String, keep: Set<String>) {
        manager.activeNotifications
            .map { it.tag.orEmpty() }
            .filter { it.startsWith(prefix) && it !in keep }
            .forEach { manager.cancel(it, ID) }
    }

    private fun tag(kind: String, packageName: String?): String = kind + (packageName ?: WHOLE)

    private companion object {
        const val CHANNEL = "limits"
        const val PREFIX = "limit_"
        const val UP = "limit_up:"
        const val GRANTED = "limit_granted:"
        const val NO_ACCESS = "limit_no_access"
        const val WHOLE = "*"
        const val ID = 1
        const val REQUEST = 0
        const val SPACE = " "
    }
}
