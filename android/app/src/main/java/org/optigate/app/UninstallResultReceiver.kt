package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.util.Log

/**
 * Hears how removing an app a parent turned down went. A failure is only
 * logged: the app is still on the phone, so the next check removes it again.
 */
class UninstallResultReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)

        if (status != PackageInstaller.STATUS_SUCCESS) {
            Log.w(TAG, "uninstall failed: ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: status}")
        }
    }

    private companion object {
        const val TAG = "OptiGate"
    }
}
