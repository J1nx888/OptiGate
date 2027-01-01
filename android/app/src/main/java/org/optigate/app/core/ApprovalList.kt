package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * The child's install approvals as the box sends them
 * (GET or POST /managed/api/v1/apps): `{on, version, approved, not_approved}`.
 * The phone keeps a copy so it can apply them while offline.
 */
class ApprovalList(
    val on: Boolean,
    val version: String,
    private val approved: Set<String>,
    private val notApproved: Set<String>,
) {

    init {
        require(version.isNotEmpty() && version.length <= MAX_VERSION) { "bad approvals version" }
        require(approved.intersect(notApproved).isEmpty()) { "an app is both approved and not approved" }
    }

    enum class Decision { APPROVED, NOT_APPROVED, WAITING }

    fun decision(packageName: String): Decision =
        when (packageName) {
            in approved -> Decision.APPROVED
            in notApproved -> Decision.NOT_APPROVED
            else -> Decision.WAITING
        }

    /** The packages a parent turned down, for the child's screen. */
    fun notApproved(): Set<String> = notApproved

    fun toJson(): JSONObject =
        JSONObject()
            .put(ON, on)
            .put(VERSION, version)
            .put(APPROVED, JSONArray(approved.sorted()))
            .put(NOT_APPROVED, JSONArray(notApproved.sorted()))

    companion object {
        /** The version the box sends while approvals are off for this phone. */
        const val OFF = "off"

        private const val MAX_VERSION = 64

        private const val ON = "on"
        private const val VERSION = "version"
        private const val APPROVED = "approved"
        private const val NOT_APPROVED = "not_approved"

        fun from(json: JSONObject): ApprovalList =
            ApprovalList(
                on = json.getBoolean(ON),
                version = json.getString(VERSION),
                approved = packages(json.getJSONArray(APPROVED)),
                notApproved = packages(json.getJSONArray(NOT_APPROVED)),
            )

        private fun packages(array: JSONArray): Set<String> =
            (0 until array.length()).map { array.getString(it) }.toSet()
    }
}
