package org.optigate.app.core

import java.time.LocalDate
import kotlin.math.roundToLong
import org.json.JSONArray
import org.json.JSONObject

/**
 * The phone's usage report (POST /managed/api/v1/usage): the household
 * day, whether the phone may count, and the minutes each counted app was
 * open that day.
 */
class UsageReport(private val day: LocalDate, private val usageAccess: Boolean, private val ownMs: Map<String, Long>) {

    init {
        require(ownMs.values.all { it >= 0 }) { "negative time" }
    }

    fun body(): ByteArray =
        JSONObject()
            .put(DATE, day.toString())
            .put(USAGE_ACCESS, usageAccess)
            .put(APPS, JSONArray(minutes().map { (app, minutes) -> JSONObject().put(PACKAGE, app).put(MINUTES, minutes) }))
            .toString()
            .toByteArray(Charsets.UTF_8)

    /** Rounded to the nearest minute, within what the box takes. */
    private fun minutes(): List<Pair<String, Long>> =
        ownMs.entries
            .sortedByDescending { it.value }
            .take(MAX_APPS)
            .map { it.key to (it.value.toDouble() / Allowance.MINUTE_MS).roundToLong().coerceAtMost(LimitPlan.MAX_MINUTES.toLong()) }

    private companion object {
        const val DATE = "date"
        const val USAGE_ACCESS = "usage_access"
        const val APPS = "apps"
        const val PACKAGE = "package"
        const val MINUTES = "minutes"

        // The most the box takes in one report.
        const val MAX_APPS = 1000
    }
}
