package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Process

/**
 * Receiving boot (before the first unlock too, internal #513), or this app's own
 * update, starts the process; OptiGateApp does the rest. BOOT_COMPLETED
 * comes at the first unlock, when safety scanning can reach the media
 * again (internal #534).
 *
 * One case needs more: the first restart after updating from a version
 * that kept its settings in ordinary storage, if the app didn't run while
 * the phone was unlocked in between. The process then started without
 * them; at the first unlock they're moved, and the process starts again
 * so every part reads them.
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) {
            return
        }

        val app = context.applicationContext as OptiGateApp

        if (app.storage.moveLeftovers()) {
            Process.killProcess(Process.myPid())
            return
        }

        app.phone.unlocked()
    }
}
