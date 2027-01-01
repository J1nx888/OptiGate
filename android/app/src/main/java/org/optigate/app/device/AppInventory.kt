package org.optigate.app.device

import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.content.pm.ResolveInfo
import android.os.Build
import org.optigate.app.core.InstalledApp

/**
 * The phone's launchable apps, plus the ones this app hid, which Android
 * no longer lists but a parent must still see to approve them again.
 */
class AppInventory(context: Context, private val store: ApprovalStore, private val pauses: PauseLedger) {

    private val packages = context.packageManager

    fun apps(): List<InstalledApp> {
        val unpausable = pauses.unpausable()

        val launchable = launchers().map { it.activityInfo.applicationInfo }
        val hidden = store.hidden().mapNotNull { hiddenInfo(it) }

        return (launchable + hidden)
            .distinctBy { it.packageName }
            .sortedBy { it.packageName }
            .map { info ->
                InstalledApp(
                    packageName = info.packageName,
                    label = info.loadLabel(packages).toString(),
                    preloaded = info.flags and ApplicationInfo.FLAG_SYSTEM != 0,
                    pausable = info.packageName !in unpausable,
                )
            }
    }

    /** The packages with an app on the launcher, so not hidden. */
    fun launchable(): Set<String> = launchers().map { it.activityInfo.packageName }.toSet()

    private fun launchers(): List<ResolveInfo> {
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)

        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packages.queryIntentActivities(intent, PackageManager.ResolveInfoFlags.of(0))
        } else {
            @Suppress("DEPRECATION")
            packages.queryIntentActivities(intent, 0)
        }
    }

    /** A hidden app is found only when uninstalled packages are asked for too. */
    private fun hiddenInfo(packageName: String): ApplicationInfo? =
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packages.getApplicationInfo(packageName, PackageManager.ApplicationInfoFlags.of(HIDDEN.toLong()))
            } else {
                @Suppress("DEPRECATION")
                packages.getApplicationInfo(packageName, HIDDEN)
            }
        } catch (e: PackageManager.NameNotFoundException) {
            null
        }

    private companion object {
        const val HIDDEN = PackageManager.MATCH_UNINSTALLED_PACKAGES
    }
}
