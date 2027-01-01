package org.optigate.app.device

import android.content.Context
import android.content.pm.PackageInstaller
import android.os.Build
import java.io.File
import org.optigate.app.InstallResultReceiver

/**
 * Installs an update of this app through a PackageInstaller session. As
 * the device owner it installs without asking; Android replaces the app in
 * place and InstallResultReceiver hears how it went.
 */
class AppInstaller(private val context: Context, private val results: ResultSender) {

    private val installer = context.packageManager.packageInstaller

    fun install(apk: File) {
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(context.packageName)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }

        val id = installer.createSession(params)

        installer.openSession(id).use { session ->
            try {
                write(session, apk)
                session.commit(results.to(InstallResultReceiver::class.java, id))
            } catch (e: Exception) {
                session.abandon()
                throw e
            }
        }
    }

    private fun write(session: PackageInstaller.Session, apk: File) {
        apk.inputStream().use { input ->
            session.openWrite(ENTRY, 0, apk.length()).use { output ->
                input.copyTo(output)
                session.fsync(output)
            }
        }
    }

    private companion object {
        const val ENTRY = "optigate.apk"
    }
}
