package org.optigate.app.device

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import org.optigate.app.AdminReceiver
import org.optigate.app.UninstallResultReceiver

/**
 * Pauses, hides and uninstalls other apps as the device owner. Each call
 * answers which apps Android refused, so the caller knows what held.
 */
class AppGate(context: Context, private val results: ResultSender) {

    private val manager = context.getSystemService(DevicePolicyManager::class.java)

    private val admin = ComponentName(context, AdminReceiver::class.java)

    private val installer = context.packageManager.packageInstaller

    /** Paused apps stay installed but won't open. Answers the apps Android won't pause. */
    fun pause(packages: Set<String>): Set<String> = suspend(packages, true)

    fun unpause(packages: Set<String>): Set<String> = suspend(packages, false)

    /** A hidden app looks uninstalled; the only way to remove an app that came with the phone. */
    fun hide(packageName: String): Boolean = manager.setApplicationHidden(admin, packageName, true)

    fun unhide(packageName: String): Boolean = manager.setApplicationHidden(admin, packageName, false)

    fun isHidden(packageName: String): Boolean = manager.isApplicationHidden(admin, packageName)

    /** Silent for the device owner; UninstallResultReceiver hears how it went. */
    fun uninstall(packageName: String) {
        installer.uninstall(packageName, results.to(UninstallResultReceiver::class.java, REQUEST))
    }

    private fun suspend(packages: Set<String>, paused: Boolean): Set<String> {
        if (packages.isEmpty()) {
            return emptySet()
        }

        return manager.setPackagesSuspended(admin, packages.toTypedArray(), paused).toSet()
    }

    private companion object {
        const val REQUEST = 0
    }
}
