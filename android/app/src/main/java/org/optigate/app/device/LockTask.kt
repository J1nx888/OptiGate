package org.optigate.app.device

import android.app.ActivityManager
import android.app.KeyguardManager
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import org.optigate.app.AdminReceiver
import org.optigate.app.SingleAppActivity

/**
 * Android's lock task mode as the device owner (internal #716): only the pinned
 * app, the phone's calling apps and this app may run, with no notifications,
 * recent apps or power menu, and no lock screen until it ends. Meanwhile
 * this app's single-app screen is the phone's home screen, so Back out of
 * the app and the Home button land there.
 */
class LockTask(private val context: Context) {

    private val manager = context.getSystemService(DevicePolicyManager::class.java)

    private val activities = context.getSystemService(ActivityManager::class.java)

    private val keyguard = context.getSystemService(KeyguardManager::class.java)

    private val admin = ComponentName(context, AdminReceiver::class.java)

    private val home = ComponentName(context, SingleAppActivity.HOME_ALIAS)

    /** Allows `packageName` and `calls` (AlwaysAllowed.whilePinned); SingleAppActivity starts the pin itself. */
    fun allow(packageName: String, calls: Set<String>) {
        manager.setLockTaskPackages(admin, (calls + packageName).toTypedArray())
        manager.setLockTaskFeatures(admin, DevicePolicyManager.LOCK_TASK_FEATURE_HOME)

        context.packageManager.setComponentEnabledSetting(
            home, PackageManager.COMPONENT_ENABLED_STATE_ENABLED, PackageManager.DONT_KILL_APP,
        )
        manager.addPersistentPreferredActivity(admin, homeFilter(), home)
    }

    /** An empty allowlist ends the pin from anywhere, also from the background. */
    fun release() {
        manager.setLockTaskPackages(admin, emptyArray())
        manager.clearPackagePersistentPreferredActivities(admin, context.packageName)

        context.packageManager.setComponentEnabledSetting(
            home, PackageManager.COMPONENT_ENABLED_STATE_DISABLED, PackageManager.DONT_KILL_APP,
        )
    }

    /** Whether Android has the phone pinned right now. */
    fun pinned(): Boolean = activities.lockTaskModeState != ActivityManager.LOCK_TASK_MODE_NONE

    /** A PIN, pattern or password is set: what ends the pin on the phone. */
    fun screenLockSet(): Boolean = keyguard.isDeviceSecure

    /** Turns the screen off, so the phone's own lock screen is what comes back. */
    fun lockScreen() {
        manager.lockNow()
    }

    private fun homeFilter(): IntentFilter =
        IntentFilter(Intent.ACTION_MAIN).apply {
            addCategory(Intent.CATEGORY_HOME)
            addCategory(Intent.CATEGORY_DEFAULT)
        }
}
