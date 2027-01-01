package org.optigate.app.core

import java.time.LocalDate
import org.json.JSONObject

/**
 * Something a parent did on the phone itself, behind the parent code, with
 * or without signal: added time, ended a pause or lock, or turned bedtime
 * or downtime off for a while. The phone acts on it at once and tells the
 * box at its next report (POST /managed/api/v1/overrides), which records
 * each one once by its `id`.
 */
class PhoneOverride(
    val id: String,
    val kind: Kind,
    val atMs: Long,
    /** Added time: the household day it's for, the app (null: the whole phone) and its minutes. */
    val day: LocalDate? = null,
    val packageName: String? = null,
    val minutes: Int? = null,
    /** Bedtime or downtime off: until when. */
    val untilMs: Long? = null,
    /** An ended pause or lock: the box's name for it, null from a box that gives it none (internal #819). */
    val holdSince: String? = null,
    /** The box has it. */
    val sent: Boolean = false,
    /** It went out at least once: the box may have it, though its answer never came. */
    val tried: Boolean = false,
) {

    enum class Kind(val key: String) {
        EXTRA_TIME("extra_time"),
        HOLD_ENDED("hold_ended"),
        SCREEN_TIME_OFF("screen_time_off"),
    }

    init {
        require(id.isNotEmpty()) { "no override id" }
        when (kind) {
            Kind.EXTRA_TIME -> require(day != null && minutes != null && minutes in 1..TimeToday.UNLIMITED_MINUTES) {
                "added time needs a day and 1 to ${TimeToday.UNLIMITED_MINUTES} minutes"
            }
            Kind.SCREEN_TIME_OFF -> require(untilMs != null && untilMs > atMs) { "bedtime off needs an end" }
            Kind.HOLD_ENDED -> Unit
        }
    }

    fun asTried(): PhoneOverride = standing(sent, tried = true)

    fun asSent(): PhoneOverride = standing(sent = true, tried = true)

    private fun standing(sent: Boolean, tried: Boolean): PhoneOverride =
        PhoneOverride(id, kind, atMs, day, packageName, minutes, untilMs, holdSince, sent, tried)

    /** What the box is sent. */
    fun body(): JSONObject =
        JSONObject()
            .put(ID, id)
            .put(KIND, kind.key)
            .put(AT_MS, atMs)
            .put(DAY, day?.toString() ?: JSONObject.NULL)
            .put(PACKAGE, packageName ?: JSONObject.NULL)
            .put(MINUTES, minutes ?: JSONObject.NULL)
            .put(UNTIL_MS, untilMs ?: JSONObject.NULL)
            .put(HOLD_SINCE, holdSince ?: JSONObject.NULL)

    /** What the phone keeps. */
    fun toJson(): JSONObject = body().put(SENT, sent).put(TRIED, tried)

    companion object {
        private const val ID = "id"
        private const val KIND = "kind"
        private const val AT_MS = "at_ms"
        private const val DAY = "day"
        private const val PACKAGE = "package"
        private const val MINUTES = "minutes"
        private const val UNTIL_MS = "until_ms"
        private const val HOLD_SINCE = "hold_since"
        private const val SENT = "sent"
        private const val TRIED = "tried"

        /** Throws IllegalArgumentException for a kept value that isn't an override. */
        fun from(json: JSONObject): PhoneOverride {
            val key = json.getString(KIND)

            return PhoneOverride(
                id = json.getString(ID),
                kind = requireNotNull(Kind.values().find { it.key == key }) { "unknown override" },
                atMs = json.getLong(AT_MS),
                day = json.optString(DAY)
                    .takeIf { !json.isNull(DAY) && it.isNotEmpty() }
                    ?.let { LimitPlan.Days.parse(it) },
                packageName = json.optString(PACKAGE).takeIf { !json.isNull(PACKAGE) && it.isNotEmpty() },
                minutes = if (json.isNull(MINUTES)) null else json.getInt(MINUTES),
                untilMs = if (json.isNull(UNTIL_MS)) null else json.getLong(UNTIL_MS),
                holdSince = if (json.isNull(HOLD_SINCE)) null else json.getString(HOLD_SINCE),
                sent = json.optBoolean(SENT, false),
                tried = json.optBoolean(TRIED, false),
            )
        }
    }
}
