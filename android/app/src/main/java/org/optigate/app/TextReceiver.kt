package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony

/** An SMS arrived (internal #535): its database row is read once the messages app wrote it. */
class TextReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) {
            return
        }

        (context.applicationContext as OptiGateApp).phone.textArrived()
    }
}
