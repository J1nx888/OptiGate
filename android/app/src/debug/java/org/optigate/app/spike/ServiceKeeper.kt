package org.optigate.app.spike

import android.Manifest
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.provider.Settings
import android.service.notification.NotificationListenerService
import org.json.JSONObject

/**
 * Turns the spike's notification listener and accessibility service back
 * on when the child switched them off. Needs WRITE_SECURE_SETTINGS, which
 * only adb can grant (at setup, over USB): section 11 of the design note.
 */
class ServiceKeeper(private val context: Context, private val log: SpikeLog) {

    private val listener = ComponentName(context, SpikeNotificationListener::class.java)

    private val accessibility = ComponentName(context, SpikeAccessibilityService::class.java)

    fun allowed(): Boolean =
        context.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) == PackageManager.PERMISSION_GRANTED

    fun restore(source: String) {
        if (!allowed()) {
            log.append(SpikeLog.SERVICES, JSONObject().put(Reconciler.SOURCE, source).put(RESULT, "no WRITE_SECURE_SETTINGS"))
            return
        }

        val listenerAdded = ensure(NOTIFICATION_LISTENERS, listener)

        val accessibilityAdded = ensure(Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, accessibility)

        if (accessibilityAdded) {
            Settings.Secure.putInt(context.contentResolver, Settings.Secure.ACCESSIBILITY_ENABLED, ON)
        }

        if (listenerAdded) {
            NotificationListenerService.requestRebind(listener)
        }

        log.append(
            SpikeLog.SERVICES,
            JSONObject()
                .put(Reconciler.SOURCE, source)
                .put(RESULT, "checked")
                .put("listenerRestored", listenerAdded)
                .put("accessibilityRestored", accessibilityAdded),
        )
    }

    /** True when the component had to be added back. */
    private fun ensure(setting: String, component: ComponentName): Boolean {
        val current = Settings.Secure.getString(context.contentResolver, setting).orEmpty()

        val entries = current.split(SEPARATOR).filter { it.isNotEmpty() }

        val flat = component.flattenToString()

        if (entries.any { ComponentName.unflattenFromString(it) == component }) {
            return false
        }

        Settings.Secure.putString(context.contentResolver, setting, (entries + flat).joinToString(SEPARATOR))

        return true
    }

    private companion object {
        // Not public in the SDK; the key Android's own settings use.
        const val NOTIFICATION_LISTENERS = "enabled_notification_listeners"
        const val SEPARATOR = ":"
        const val ON = 1
        const val RESULT = "result"
    }
}
