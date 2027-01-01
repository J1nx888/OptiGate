package org.optigate.app.core

import org.json.JSONObject

/**
 * How far the 60-day setup scan is (internal #534 slice 3e), for the heartbeat:
 * how many photos it has finished and how many are left, and why it
 * waits. Counts only. A photo already checked before, found again, counts
 * in neither.
 */
class SetupProgress(val done: Int, val left: Int, val waiting: Waiting?) {

    init {
        require(done >= 0 && left >= 0) { "negative count" }
        require(left > 0 || waiting == null) { "only a scan with photos left waits" }
    }

    /** It runs only while the phone is plugged in (owner, 2026-12-02), and while the photos to send leave room. */
    enum class Waiting(val key: String) {
        CHARGING("charging"),
        ROOM("room"),
    }

    fun addTo(json: JSONObject) {
        json.put("safety_setup_total", done + left)
            .put("safety_setup_left", left)
            .put("safety_setup_waiting", waiting?.key ?: JSONObject.NULL)
    }
}
