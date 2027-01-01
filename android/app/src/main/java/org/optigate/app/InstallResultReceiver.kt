package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import org.optigate.app.core.UpdateRefused
import org.optigate.app.device.ReportLog

/**
 * Hears how an update's install went. A successful one replaces this app,
 * so only failures are recorded, for the app's screen and the box.
 */
class InstallResultReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)

        if (status == PackageInstaller.STATUS_SUCCESS) {
            return
        }

        val reason = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: status.toString()
        val storage = (context.applicationContext as OptiGateApp).storage
        ReportLog(storage.context).updateRefused(UpdateRefused.Reason.NOT_INSTALLED, reason)
    }
}
