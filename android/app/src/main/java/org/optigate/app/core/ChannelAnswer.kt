package org.optigate.app.core

import org.json.JSONObject

/**
 * The box's answer on the held connection (internal #532): whether to check in
 * now, and the request it stands at, which the next held request sends
 * back so the box answers at once only for something newer.
 */
class ChannelAnswer(val checkIn: Boolean, val seen: Long) {

    init {
        require(seen >= 0) { "negative request" }
    }

    companion object {
        fun from(json: JSONObject): ChannelAnswer =
            ChannelAnswer(json.getBoolean(CHECK_IN), json.getLong(SEEN))

        const val SEEN = "seen"

        private const val CHECK_IN = "check_in"
    }
}
