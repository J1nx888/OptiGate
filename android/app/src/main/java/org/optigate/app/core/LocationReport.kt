package org.optigate.app.core

import org.json.JSONObject

/**
 * What a heartbeat says about the phone's location while sharing is on
 * (internal #532): how it stands, once there is one the last position, and the
 * Locate now it answers, if any.
 */
class LocationReport(val state: State, val fix: LocationFix?, val located: Long? = null) {

    init {
        require((state == State.SHARING) == (fix != null)) { "a position goes with sharing, and only with it" }
        require(located == null || located > 0) { "a Locate now is a positive time" }
    }

    enum class State(val key: String) {
        SHARING("sharing"),
        WAITING("waiting"),
        LOCATION_OFF("location_off"),
        NO_PERMISSION("no_permission"),
    }

    fun addTo(json: JSONObject) {
        json.put("location_state", state.key)

        located?.let { json.put("location_located", it) }

        fix?.let {
            json.put("location_latitude_e7", it.latitudeE7)
                .put("location_longitude_e7", it.longitudeE7)
                .put("location_accuracy_m", it.accuracyM)
                .put("location_fixed_ms", it.fixedMs)
                .put("location_provider", it.provider)
        }
    }

    companion object {
        /** With the last position, or still waiting for one that isn't dated in the future. */
        fun withPosition(fix: LocationFix?, nowMs: Long, located: Long?): LocationReport =
            if (fix == null || fix.ahead(nowMs)) {
                LocationReport(State.WAITING, null)
            } else {
                LocationReport(State.SHARING, fix, located)
            }
    }
}
