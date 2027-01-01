package org.optigate.app.core

import org.json.JSONObject

/**
 * What a heartbeat says about the safety alerts the box hasn't taken yet
 * (internal #819): how many the phone holds and when it made the oldest, so a
 * parent can hear that alerts aren't getting through. Never what they say.
 */
class UnsentAlerts(private val count: Int, private val sinceMs: Long?) {

    init {
        require(count >= 0) { "negative count" }
        require((count == 0) == (sinceMs == null)) { "the oldest alert exactly when one waits" }
    }

    fun addTo(json: JSONObject) {
        json.put("safety_unsent", count)
            .put("safety_unsent_since_ms", sinceMs ?: JSONObject.NULL)
    }
}
