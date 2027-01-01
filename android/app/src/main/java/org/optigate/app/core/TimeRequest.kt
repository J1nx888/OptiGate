package org.optigate.app.core

import org.json.JSONObject

/**
 * A child's request for more time as the box answers it
 * (POST /managed/api/v1/time-requests): `{id, package, status, minutes}`,
 * `package` null for the whole phone and `minutes` what a parent granted.
 */
class TimeRequest(val id: Long, val packageName: String?, val status: Status, val minutes: Int?) {

    init {
        require(id > 0) { "bad request id" }
        require(status != Status.GRANTED || (minutes != null && minutes > 0)) { "a grant without minutes" }
    }

    enum class Status(val key: String) {
        WAITING("waiting"),
        GRANTED("granted"),
        DECLINED("declined"),
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put(ID, id)
            .put(PACKAGE, packageName ?: JSONObject.NULL)
            .put(STATUS, status.key)
            .put(MINUTES, minutes ?: JSONObject.NULL)

    companion object {
        private const val ID = "id"
        private const val PACKAGE = "package"
        private const val STATUS = "status"
        private const val MINUTES = "minutes"

        /** Throws IllegalArgumentException for an answer that isn't a request. */
        fun from(json: JSONObject): TimeRequest {
            val key = json.getString(STATUS)

            return TimeRequest(
                id = json.getLong(ID),
                packageName = if (json.isNull(PACKAGE)) null else json.getString(PACKAGE),
                status = Status.values().firstOrNull { it.key == key } ?: throw IllegalArgumentException("bad status"),
                minutes = if (json.isNull(MINUTES)) null else json.getInt(MINUTES),
            )
        }
    }
}
