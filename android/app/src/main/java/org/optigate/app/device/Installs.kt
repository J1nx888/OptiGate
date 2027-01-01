package org.optigate.app.device

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build

/** When each app was first installed, so a mark can be tied to one install of it. */
class Installs(context: Context) {

    private val packages = context.packageManager

    /** Null when the package isn't installed; an app this app hid still counts as installed. */
    fun installedAt(packageName: String): Long? =
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packages.getPackageInfo(packageName, PackageManager.PackageInfoFlags.of(HIDDEN.toLong())).firstInstallTime
            } else {
                @Suppress("DEPRECATION")
                packages.getPackageInfo(packageName, HIDDEN).firstInstallTime
            }
        } catch (e: PackageManager.NameNotFoundException) {
            null
        }

    /** Whether the phone can use it now: an app this app hid can't be. */
    fun usable(packageName: String): Boolean =
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packages.getPackageInfo(packageName, PackageManager.PackageInfoFlags.of(0))
            } else {
                @Suppress("DEPRECATION")
                packages.getPackageInfo(packageName, 0)
            }

            true
        } catch (e: PackageManager.NameNotFoundException) {
            false
        }

    private companion object {
        const val HIDDEN = PackageManager.MATCH_UNINSTALLED_PACKAGES
    }
}
