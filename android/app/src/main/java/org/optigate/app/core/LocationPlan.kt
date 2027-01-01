package org.optigate.app.core

/**
 * Whether a parent turned on location sharing for this phone (internal #532),
 * and whether Location stays locked on while it is. Locked needs sharing.
 */
class LocationPlan(val share: Boolean, val lock: Boolean) {

    init {
        require(share || !lock) { "Location can't be locked on without sharing" }
    }

    companion object {
        val OFF = LocationPlan(share = false, lock = false)
    }
}
