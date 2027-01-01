package org.optigate.app.core

import java.time.DateTimeException
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeParseException
import org.json.JSONArray
import org.json.JSONObject

/**
 * The person's daily and per-app limits as the box sends them
 * (GET /managed/api/v1/limits): `{version, time_zone, days, apps}`, the
 * minutes a day for yesterday through two weeks ahead (null: no limit)
 * and minutes a day per app. The phone keeps a copy, so it counts and
 * pauses with no signal. Days start at midnight in the household's zone.
 */
class LimitPlan(
    val version: String,
    private val zone: ZoneId,
    private val days: Map<LocalDate, Int?>,
    val apps: Map<String, Int>,
) {

    init {
        require(version.isNotEmpty() && version.length <= MAX_VERSION) { "bad limits version" }
        require(days.values.filterNotNull().all { it in 0..MAX_MINUTES }) { "a day's limit is out of range" }
        require(apps.values.all { it in 0..MAX_MINUTES }) { "an app's limit is out of range" }
    }

    /** The household day `nowMs` falls on. */
    fun today(nowMs: Long): LocalDate = Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate()

    /** When the household day `nowMs` falls on began. */
    fun startOfDayMs(nowMs: Long): Long = today(nowMs).atStartOfDay(zone).toInstant().toEpochMilli()

    /** The day's minutes for the whole phone, or null for no limit. */
    fun minutesOn(day: LocalDate): Int? = days[day]

    /** Whether anything is limited on `day`: the whole phone or an app. */
    fun limited(day: LocalDate): Boolean = minutesOn(day) != null || apps.isNotEmpty()

    fun toJson(): JSONObject =
        JSONObject()
            .put(VERSION, version)
            .put(TIME_ZONE, zone.id)
            .put(DAYS, JSONArray(days.entries.sortedBy { it.key }.map { day(it.key, it.value) }))
            .put(APPS, JSONArray(apps.entries.sortedBy { it.key }.map { app(it.key, it.value) }))

    companion object {
        /** The version a box from before slice 5 implies: no limits. */
        const val NONE = "none"

        /** Nothing limited, ever: before the first answer, or from an older box. */
        val EMPTY = LimitPlan(NONE, ZoneId.systemDefault(), emptyMap(), emptyMap())

        const val MAX_MINUTES = 24 * 60

        private const val MAX_VERSION = 64

        private const val VERSION = "version"
        private const val TIME_ZONE = "time_zone"
        private const val DAYS = "days"
        private const val APPS = "apps"
        private const val DATE = "date"
        private const val MINUTES = "minutes"
        private const val PACKAGE = "package"

        /** Throws IllegalArgumentException for an answer that isn't a limits plan. */
        fun from(json: JSONObject): LimitPlan {
            val days = json.getJSONArray(DAYS)
            val apps = json.getJSONArray(APPS)

            return LimitPlan(
                version = json.getString(VERSION),
                zone = zone(json.getString(TIME_ZONE)),
                days = (0 until days.length()).map { days.getJSONObject(it) }.associate { date(it) to minutes(it) },
                apps = (0 until apps.length()).map { apps.getJSONObject(it) }.associate { it.getString(PACKAGE) to it.getInt(MINUTES) },
            )
        }

        private fun day(date: LocalDate, minutes: Int?): JSONObject =
            JSONObject()
                .put(DATE, date.toString())
                .put(MINUTES, minutes ?: JSONObject.NULL)

        private fun app(packageName: String, minutes: Int): JSONObject =
            JSONObject()
                .put(PACKAGE, packageName)
                .put(MINUTES, minutes)

        private fun minutes(json: JSONObject): Int? = if (json.isNull(MINUTES)) null else json.getInt(MINUTES)

        private fun date(json: JSONObject): LocalDate = Days.parse(json.getString(DATE))

        private fun zone(text: String): ZoneId =
            try {
                ZoneId.of(text)
            } catch (e: DateTimeException) {
                throw IllegalArgumentException("bad time zone", e)
            }
    }

    /** Reads a `YYYY-MM-DD` date the box sent. */
    object Days {
        fun parse(text: String): LocalDate =
            try {
                LocalDate.parse(text)
            } catch (e: DateTimeParseException) {
                throw IllegalArgumentException("bad date", e)
            }
    }
}
