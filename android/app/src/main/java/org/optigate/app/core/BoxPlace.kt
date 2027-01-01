package org.optigate.app.core

import org.json.JSONObject

/**
 * The box's name and its address on the home network: from the enrolment
 * code first, then from the policy, as either can change (internal #819).
 */
data class BoxPlace(val host: String, val address: String) {

    init {
        require(EnrolmentCode.HOST.matches(host)) { "bad host" }
        require(EnrolmentCode.IPV4.matches(address)) { "bad address" }
    }

    companion object {
        /** Null for none or one that can't be right: the phone keeps the place it knows. */
        fun from(json: JSONObject?): BoxPlace? {
            val host = json?.optString("host").orEmpty().lowercase()
            val address = json?.optString("address").orEmpty()

            return if (EnrolmentCode.HOST.matches(host) && EnrolmentCode.IPV4.matches(address)) {
                BoxPlace(host, address)
            } else {
                null
            }
        }
    }
}
