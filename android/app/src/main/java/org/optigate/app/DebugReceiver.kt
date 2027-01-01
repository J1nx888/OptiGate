package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** The debugging alarm: a USB debugging window ends now (internal #549). */
class DebugReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val app = context.applicationContext as OptiGateApp

        app.phone.debuggingDue { pending.finish() }
    }
}
