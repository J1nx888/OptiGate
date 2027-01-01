package org.optigate.app.core

import java.time.LocalDate
import org.json.JSONArray
import org.json.JSONObject

/**
 * What the box answers a usage report with (POST /managed/api/v1/usage):
 * for one day, the minutes the person's other phones used, a parent's
 * extra time and the person's requests for more time. It counts only on
 * its own day. The phone keeps with it which of the changes a parent made
 * on the phone (PhoneOverride) `extra` holds, by id, so each counts once.
 */
class LimitShare(
    val date: LocalDate,
    val others: Minutes,
    val extra: Minutes,
    val requests: List<TimeRequest>,
    val counted: Set<String> = emptySet(),
) {

    /** Minutes for the whole phone and per app. */
    class Minutes(val total: Int, private val apps: Map<String, Int>) {

        init {
            require(total >= 0 && apps.values.all { it >= 0 }) { "negative minutes" }
        }

        fun of(packageName: String): Int = apps[packageName] ?: 0

        /** These minutes and `other`'s together, app by app. */
        operator fun plus(other: Minutes): Minutes =
            Minutes(total + other.total, (apps.keys + other.apps.keys).associateWith { of(it) + other.of(it) })

        fun toJson(): JSONObject =
            JSONObject()
                .put(TOTAL, total)
                .put(APPS, JSONObject(apps))

        companion object {
            val NONE = Minutes(0, emptyMap())

            fun from(json: JSONObject): Minutes {
                val apps = json.getJSONObject(APPS)

                return Minutes(json.getInt(TOTAL), apps.keys().asSequence().associateWith { apps.getInt(it) })
            }
        }
    }

    /** This share when it is for `day`, else one with nothing in it. */
    fun on(day: LocalDate): LimitShare = if (day == date) this else empty(day)

    /** The latest request for the whole phone (`packageName` null) or one app. */
    fun latest(packageName: String?): TimeRequest? =
        requests.filter { it.packageName == packageName }.maxByOrNull { it.id }

    fun granted(): List<TimeRequest> = requests.filter { it.status == TimeRequest.Status.GRANTED }

    /** The share with `minutes` more extra time, added on the phone (PhoneOverride). */
    fun withExtra(minutes: Minutes): LimitShare = LimitShare(date, others, extra + minutes, requests, counted)

    /** The share with the added time in `ids` named as part of its extra time. */
    fun counting(ids: Set<String>): LimitShare = LimitShare(date, others, extra, requests, ids)

    /** The share with the extra time of `other`, one for the same day. */
    fun withExtraOf(other: LimitShare): LimitShare = LimitShare(date, others, other.extra, requests, other.counted)

    /** The share with `request` added, or replacing the one with its id. */
    fun withRequest(request: TimeRequest): LimitShare =
        LimitShare(date, others, extra, requests.filter { it.id != request.id } + request, counted)

    fun toJson(): JSONObject =
        JSONObject()
            .put(DATE, date.toString())
            .put(OTHERS, others.toJson())
            .put(EXTRA, extra.toJson())
            .put(REQUESTS, JSONArray(requests.map { it.toJson() }))
            .put(COUNTED, JSONArray(counted.sorted()))

    companion object {
        private const val DATE = "date"
        private const val OTHERS = "others"
        private const val EXTRA = "extra"
        private const val REQUESTS = "requests"
        private const val COUNTED = "counted"
        private const val TOTAL = "total"
        private const val APPS = "apps"

        fun empty(day: LocalDate): LimitShare = LimitShare(day, Minutes.NONE, Minutes.NONE, emptyList())

        /** Throws IllegalArgumentException for an answer that isn't a share. */
        fun from(json: JSONObject): LimitShare {
            val requests = json.getJSONArray(REQUESTS)
            val counted = json.optJSONArray(COUNTED) ?: JSONArray()

            return LimitShare(
                date = LimitPlan.Days.parse(json.getString(DATE)),
                others = Minutes.from(json.getJSONObject(OTHERS)),
                extra = Minutes.from(json.getJSONObject(EXTRA)),
                requests = (0 until requests.length()).map { TimeRequest.from(requests.getJSONObject(it)) },
                counted = (0 until counted.length()).map { counted.getString(it) }.toSet(),
            )
        }
    }
}
