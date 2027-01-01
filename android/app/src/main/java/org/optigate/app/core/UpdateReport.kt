package org.optigate.app.core

import org.json.JSONObject

/** An update the phone couldn't take (internal #599), until it takes one or none is on offer. */
class RefusedUpdate(val versionCode: Long, private val versionName: String, private val reason: UpdateRefused.Reason) {

    init {
        require(versionCode > 0) { "a refused version must be positive" }
    }

    /** Installed since, or overtaken by a newer one. */
    fun isPast(installedVersion: Long): Boolean = versionCode <= installedVersion

    /** A name the box wouldn't take must not cost the check-in: its number then. */
    fun addTo(json: JSONObject) {
        json.put("update_refused_version", if (NAME.matches(versionName)) versionName else versionCode.toString())
            .put("update_refused_reason", reason.word)
    }

    private companion object {
        val NAME = Regex("[0-9A-Za-z.+-]{1,32}")
    }
}

/** What a heartbeat says about the app's updates (internal #599): the one refused, and how large one the phone can take now. */
class UpdateReport(private val refused: RefusedUpdate?, private val room: UpdateRoom) {

    fun addTo(json: JSONObject) {
        json.put("update_max_bytes", room.largest())

        refused?.addTo(json)
    }
}
