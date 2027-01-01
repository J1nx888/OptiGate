package org.optigate.app.device

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentSender
import android.os.Build

/**
 * Where PackageInstaller sends how an install or uninstall went: mutable,
 * so it can add its status; explicit, so only this app's receiver gets it.
 */
class ResultSender(private val context: Context) {

    fun to(receiver: Class<out BroadcastReceiver>, request: Int): IntentSender {
        val intent = Intent(context, receiver)

        val mutable = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0

        return PendingIntent.getBroadcast(context, request, intent, PendingIntent.FLAG_UPDATE_CURRENT or mutable)
            .intentSender
    }
}
