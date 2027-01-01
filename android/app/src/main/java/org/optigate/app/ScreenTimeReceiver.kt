package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** The screen time alarm: a bedtime or downtime period starts or ends now. */
class ScreenTimeReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val app = context.applicationContext as OptiGateApp

        app.phone.screenTimeDue { pending.finish() }
    }
}
