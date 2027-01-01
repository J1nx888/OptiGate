package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** The child dismissed a parent's message (internal #532): it counts as read. */
class MessageReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getLongExtra(MESSAGE, NONE)

        if (id <= NONE) {
            return
        }

        val pending = goAsync()
        val app = context.applicationContext as OptiGateApp

        app.phone.messagesRead(listOf(id)) { pending.finish() }
    }

    companion object {
        /** The dismissed message's id. */
        const val MESSAGE = "org.optigate.app.MESSAGE"

        private const val NONE = 0L
    }
}
