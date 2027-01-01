package org.optigate.app.device

import okhttp3.Call
import okhttp3.EventListener

/** Whether any of a request left for the server, or it failed while connecting. */
class SentWatch : EventListener() {

    @Volatile
    var sent = false
        private set

    override fun requestHeadersStart(call: Call) {
        sent = true
    }
}
