package org.optigate.app.device

import android.content.Context
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.content.pm.Signature
import android.os.Build
import java.io.File
import org.optigate.app.core.AppRelease
import org.optigate.app.core.UpdateRefused
import org.optigate.app.core.UpdateRefused.Reason

/**
 * Checks a downloaded APK is this app, at the offered version, signed with
 * the installed app's key. Android checks the key again when it installs.
 */
class UpdateCheck(context: Context) {

    private val packages = context.packageManager

    private val packageName = context.packageName

    fun check(apk: File, release: AppRelease) {
        val update = archiveInfo(apk) ?: throw UpdateRefused(Reason.UNREADABLE)

        if (update.packageName != packageName) {
            throw UpdateRefused(Reason.OTHER_APP)
        }

        if (update.longVersionCode != release.versionCode) {
            throw UpdateRefused(Reason.OTHER_VERSION)
        }

        if (signers(update) != signers(installedInfo())) {
            throw UpdateRefused(Reason.OTHER_KEY)
        }
    }

    private fun signers(info: PackageInfo): Set<Signature> =
        info.signingInfo?.apkContentsSigners?.toSet() ?: throw UpdateRefused(Reason.UNREADABLE)

    private fun archiveInfo(apk: File): PackageInfo? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packages.getPackageArchiveInfo(apk.path, PackageManager.PackageInfoFlags.of(SIGNERS.toLong()))
        } else {
            @Suppress("DEPRECATION")
            packages.getPackageArchiveInfo(apk.path, SIGNERS)
        }

    private fun installedInfo(): PackageInfo =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packages.getPackageInfo(packageName, PackageManager.PackageInfoFlags.of(SIGNERS.toLong()))
        } else {
            @Suppress("DEPRECATION")
            packages.getPackageInfo(packageName, SIGNERS)
        }

    private companion object {
        const val SIGNERS = PackageManager.GET_SIGNING_CERTIFICATES
    }
}
