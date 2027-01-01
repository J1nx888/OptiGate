package org.optigate.app.core

import org.json.JSONObject

/**
 * What the heartbeat says about the photos and videos found (internal #534,
 * the internal design notes 4.9): how many wait to be checked, when
 * the oldest of them was found, how many were deleted before they could be
 * checked, and how many were checked (slice 2d), since scanning was turned
 * on; `waiting` counts only new ones, and `setup` says how far the 60-day
 * setup scan is (slice 3e), and `unsent` which alerts still wait for the
 * box. Counts only: never what a check decided.
 */
class SafetyBacklog(
    val waiting: Int,
    val oldestFoundMs: Long?,
    val vanished: Int,
    val checked: Int = 0,
    val setup: SetupProgress? = null,
    val unsent: UnsentAlerts? = null,
) {

    init {
        require(waiting >= 0 && vanished >= 0 && checked >= 0) { "negative count" }
        require((waiting == 0) == (oldestFoundMs == null)) { "the oldest waiting item exactly when one waits" }
    }

    fun addTo(json: JSONObject) {
        json.put("safety_waiting", waiting)
            .put("safety_oldest_found_ms", oldestFoundMs ?: JSONObject.NULL)
            .put("safety_vanished", vanished)
            .put("safety_checked", checked)

        setup?.addTo(json)
        unsent?.addTo(json)
    }
}
