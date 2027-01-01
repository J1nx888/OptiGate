package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** The emergency bypass's alarm: its time is up. */
class BypassReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val app = context.applicationContext as OptiGateApp

        app.phone.bypassDue { pending.finish() }
    }
}
