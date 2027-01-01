package org.optigate.app.device

import android.content.Context
import android.content.Intent
import org.optigate.app.ChannelService

/** Starts the held connection's service; starting it again while it runs changes nothing (internal #532). */
class ChannelStarter(private val context: Context) {

    fun start() {
        context.startForegroundService(Intent(context, ChannelService::class.java))
    }
}
