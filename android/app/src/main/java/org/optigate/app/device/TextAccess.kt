package org.optigate.app.device

import android.Manifest
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.provider.Settings
import android.provider.Telephony
import org.optigate.app.TextScreenService
import org.optigate.app.core.TextAccessState

/**
 * The app's access to text messages (internal #535, design note 11.1): the SMS
 * and contacts permissions, granted and locked by the device owner while a
 * parent has scanning on, and the screen reader for Google Messages, which
 * reads its notifications too. A device owner can't turn that on; with
 * WRITE_SECURE_SETTINGS, granted over USB at setup (android/README.md),
 * the app turns it back on whenever it was switched off. (Android 17 keeps
 * its own list of notification listeners and puts the setting back from
 * it, so a listener can't be turned on this way: seen on Test-S23.)
 */
class TextAccess(private val context: Context) {

    private val grants = OwnerGrants(context, PERMISSIONS)

    private val screen = ComponentName(context, TextScreenService::class.java)

    fun allow(): Boolean = grants.allow()

    fun deny() {
        grants.deny()
    }

    fun permissions(): List<String> = grants.permissions()

    /** The screen reader on, put back if the child switched it off; nothing without WRITE_SECURE_SETTINGS. */
    fun keepServices() {
        if (!canWriteSettings()) {
            return
        }

        if (ensure(Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, screen)) {
            Settings.Secure.putInt(context.contentResolver, Settings.Secure.ACCESSIBILITY_ENABLED, ON)
        }
    }

    /** Scanning is off: the screen reader is taken off again. */
    fun dropServices() {
        if (!canWriteSettings()) {
            return
        }

        remove(Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, screen)
    }

    /** Reads only whether one row id can be read, never a text. */
    fun state(): TextAccessState =
        TextAccessState(
            granted = grants.granted(),
            readable = readable(),
            screen = listed(Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, screen),
        )

    private fun canWriteSettings(): Boolean =
        context.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) == PackageManager.PERMISSION_GRANTED

    private fun readable(): Boolean =
        try {
            context.contentResolver.query(Telephony.Sms.CONTENT_URI, ID_ONLY, null, null, null)?.use { true } ?: false
        } catch (e: SecurityException) {
            false
        }

    private fun entries(setting: String): List<String> =
        Settings.Secure.getString(context.contentResolver, setting).orEmpty().split(SEPARATOR).filter { it.isNotEmpty() }

    private fun listed(setting: String, component: ComponentName): Boolean =
        entries(setting).any { ComponentName.unflattenFromString(it) == component }

    /** True when it had to be added back. */
    private fun ensure(setting: String, component: ComponentName): Boolean {
        if (listed(setting, component)) {
            return false
        }

        val added = entries(setting) + component.flattenToString()

        Settings.Secure.putString(context.contentResolver, setting, added.joinToString(SEPARATOR))

        return true
    }

    private fun remove(setting: String, component: ComponentName) {
        if (!listed(setting, component)) {
            return
        }

        val kept = entries(setting).filter { ComponentName.unflattenFromString(it) != component }

        Settings.Secure.putString(context.contentResolver, setting, kept.joinToString(SEPARATOR))
    }

    private companion object {
        const val SEPARATOR = ":"
        const val ON = 1

        val ID_ONLY = arrayOf(Telephony.Sms._ID)

        val PERMISSIONS = listOf(
            Manifest.permission.READ_SMS,
            Manifest.permission.RECEIVE_SMS,
            Manifest.permission.READ_CONTACTS,
        )
    }
}
