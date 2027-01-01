package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * What the box tells the app to apply: `{version, remove, hold, apps,
 * time, limits, app}`, where `hold` is a parent's pause or lock, `apps` the
 * install approvals' version, `time` the screen time plan's, `limits`
 * the daily limits' (an older box sends none, which reads as off),
 * `app` the app version on offer (null when none, or from an older box),
 * `location` with `location_lock` whether to share the phone's
 * location (an older box sends neither, which reads as off), `locate`
 * the Locate now waiting for a fresh position, or null, and
 * `debugging_until_ms` the end of a USB debugging window a parent opened,
 * or null (an older box sends none, which keeps it locked),
 * `messages` whether a parent's messages wait to be fetched (an older box
 * sends none: none wait), `safety_scan` whether a parent turned on
 * safety scanning (internal #534; an older box sends none, which reads as off),
 * `safety_off` what it must not flag (an older box sends none: nothing),
 * `bypass_end` whether a parent asked on the dashboard to end an
 * emergency bypass (an older box sends none: no), `endpoints` where
 * the phone finds the box (an older box sends none: the phone keeps its own),
 * `single_app_end` the start (ms) of the single-app mode a parent
 * ended on the dashboard (internal #716; an older box sends none: none),
 * `hold_since` the box's name for the pause or lock, when it began
 * (internal #819; an older box gives it none), and `box` its name and home
 * address as they are now (an older box, or one that was just renamed,
 * sends none: the phone keeps those it has).
 */
class BoxPolicy(
    val version: Int,
    val remove: Boolean,
    val apps: String,
    val time: String,
    val limits: String,
    val hold: Hold?,
    val app: Long?,
    val location: LocationPlan,
    val locate: Long?,
    val debuggingUntilMs: Long?,
    val messages: Boolean,
    val safetyScan: Boolean,
    val safetyOff: Set<String> = emptySet(),
    val bypassEnd: Boolean = false,
    val endpoints: List<String> = emptyList(),
    val singleAppEnd: Long? = null,
    val box: BoxPlace? = null,
    val holdSince: String? = null,
) {

    init {
        require(version >= 0) { "negative policy version" }
        require(apps.isNotEmpty()) { "no approvals version" }
        require(time.isNotEmpty()) { "no screen time version" }
        require(limits.isNotEmpty()) { "no limits version" }
        require(app == null || app > 0) { "the offered app version must be positive" }
        require(locate == null || locate > 0) { "a Locate now is a positive time" }
    }

    companion object {
        fun from(json: JSONObject): BoxPolicy =
            BoxPolicy(
                json.getInt("version"),
                json.getBoolean("remove"),
                json.optString("apps", ApprovalList.OFF),
                json.optString("time", TimePlan.NONE),
                json.optString("limits", LimitPlan.NONE),
                Hold.from(if (json.isNull(HOLD)) null else json.getString(HOLD)),
                if (json.isNull(APP)) null else json.getLong(APP),
                location(json),
                if (json.isNull(LOCATE)) null else json.getLong(LOCATE),
                if (json.isNull(DEBUGGING_UNTIL)) null else json.getLong(DEBUGGING_UNTIL),
                json.optBoolean(MESSAGES, false),
                json.optBoolean(SAFETY_SCAN, false),
                words(json.optJSONArray(SAFETY_OFF)).toSet(),
                json.optBoolean(BYPASS_END, false),
                words(json.optJSONArray(ENDPOINTS)).filter(TunnelEndpoints::valid),
                if (json.isNull(SINGLE_APP_END)) null else json.getLong(SINGLE_APP_END),
                BoxPlace.from(json.optJSONObject(BOX)),
                if (json.isNull(HOLD_SINCE)) null else json.getString(HOLD_SINCE),
            )

        private fun words(array: JSONArray?): List<String> =
            if (array == null) emptyList() else (0 until array.length()).map { array.getString(it) }

        private fun location(json: JSONObject): LocationPlan {
            val share = json.optBoolean(LOCATION, false)

            return LocationPlan(share, share && json.optBoolean(LOCATION_LOCK, false))
        }

        private const val HOLD = "hold"
        private const val HOLD_SINCE = "hold_since"
        private const val APP = "app"
        private const val LOCATION = "location"
        private const val LOCATION_LOCK = "location_lock"
        private const val LOCATE = "locate"
        private const val DEBUGGING_UNTIL = "debugging_until_ms"
        private const val MESSAGES = "messages"
        private const val SAFETY_SCAN = "safety_scan"
        private const val SAFETY_OFF = "safety_off"
        private const val BYPASS_END = "bypass_end"
        private const val ENDPOINTS = "endpoints"
        private const val SINGLE_APP_END = "single_app_end"
        private const val BOX = "box"
    }
}
