package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** The report alarm: five minutes since the last report. */
class ReportReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val app = context.applicationContext as OptiGateApp

        app.phone.reportDue { pending.finish() }
    }
}
