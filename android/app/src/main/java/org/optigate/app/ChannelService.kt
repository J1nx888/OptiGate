package org.optigate.app

import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import org.optigate.app.device.ChannelLoop
import org.optigate.app.device.ChannelNotice
import org.optigate.app.device.Phone

/**
 * Keeps the app's held connection to the box open on its own thread
 * (internal #532), so a parent's Locate now reaches the phone in seconds. A
 * foreground service, so Android lets it use the network while the phone
 * sleeps; it stops by itself once the phone isn't managed.
 */
class ChannelService : Service() {

    private var loop: ChannelLoop? = null

    private var thread: Thread? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(ChannelNotice.ID, ChannelNotice(this).build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)

        val phone = (application as OptiGateApp).phone

        if (!phone.channelWanted()) {
            stopSelf()
            return START_NOT_STICKY
        }

        if (thread?.isAlive != true) {
            val next = phone.channelLoop()
            loop = next
            thread = Thread({ runLoop(next, phone) }, THREAD).also { it.start() }
        }

        return START_STICKY
    }

    override fun onDestroy() {
        loop?.stop()
        thread?.interrupt()
        loop = null
        thread = null

        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    /** Ended by onDestroy, or because the phone isn't managed any more: only then the service stops. */
    private fun runLoop(next: ChannelLoop, phone: Phone) {
        next.run()

        if (!phone.channelWanted()) {
            stopSelf()
        }
    }

    private companion object {
        const val THREAD = "box-channel"
    }
}
