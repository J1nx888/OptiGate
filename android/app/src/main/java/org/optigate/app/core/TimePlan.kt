package org.optigate.app.core

import java.time.Instant
import java.time.format.DateTimeParseException
import org.json.JSONArray
import org.json.JSONObject

/**
 * The phone's bedtime and downtime as the box sends them
 * (GET /managed/api/v1/time): `{version, periods, bedtime_apps}`, each
 * period `{start, end, bedtime, apps, only?}` in UTC. The phone keeps a
 * copy, so a period starts and ends on time with no signal.
 */
class TimePlan(
    val version: String,
    private val periods: List<Period>,
    private val bedtimeApps: Set<String>,
) {

    init {
        require(version.isNotEmpty() && version.length <= MAX_VERSION) { "bad screen time version" }
        require(periods.zipWithNext().all { (a, b) -> a.endMs <= b.startMs }) { "periods overlap or are out of order" }
    }

    /**
     * One stretch of bedtime, or of downtime pausing `apps`. With `only`
     * (internal #718, "only these apps work") every app but those and calls is
     * paused too, apps installed later included.
     */
    class Period(
        val startMs: Long,
        val endMs: Long,
        val bedtime: Boolean,
        val apps: Set<String>,
        val only: Set<String>? = null,
    ) {

        init {
            require(startMs < endMs) { "a period ends before it starts" }
        }

        fun covers(nowMs: Long): Boolean = nowMs in startMs until endMs

        fun toJson(): JSONObject =
            JSONObject()
                .put(START, Instant.ofEpochMilli(startMs).toString())
                .put(END, Instant.ofEpochMilli(endMs).toString())
                .put(BEDTIME, bedtime)
                .put(APPS, JSONArray(apps.sorted()))
                .apply { only?.let { put(ONLY, JSONArray(it.sorted())) } }
    }

    /** The period in effect at `nowMs`, or null. */
    fun at(nowMs: Long): Period? = periods.firstOrNull { it.covers(nowMs) }

    /** Until when a parent's "off until `wantedMs`" lasts: at most the period on at `nowMs` (internal #819); null when none is. */
    fun offUntil(wantedMs: Long, nowMs: Long): Long? = at(nowMs)?.let { minOf(wantedMs, it.endMs) }

    /** The next moment a period starts or ends after `nowMs`, or null when none is left. */
    fun nextChangeMs(nowMs: Long): Long? =
        periods
            .flatMap { listOf(it.startMs, it.endMs) }
            .filter { it > nowMs }
            .minOrNull()

    /**
     * The apps screen time pauses at `nowMs`. At bedtime that is every app
     * but the `allowed` ones and the child's bedtime apps; in downtime, the
     * period's apps, and with its `only` every app but those and `calls`
     * (the dialer and this app: no texting or clock). Apps Android won't
     * pause are always left alone.
     */
    fun pausedAt(nowMs: Long, apps: List<InstalledApp>, allowed: Set<String>, calls: Set<String>): Set<String> {
        val period = at(nowMs) ?: return emptySet()

        if (period.bedtime) {
            return bedtimePaused(apps, allowed)
        }

        val pausable = InstalledApp.pausable(apps)
        val listed = pausable.intersect(period.apps) - allowed
        val others = period.only?.let { pausable - calls - it }.orEmpty()

        return listed + others
    }

    /**
     * The next change after `nowMs` worth reminding the child of, or null.
     * Until `offUntilMs` a parent has bedtime and downtime turned off; a
     * period still on then starts at that moment. Downtime that pauses
     * nothing on this phone doesn't count.
     */
    fun changeAhead(
        nowMs: Long,
        offUntilMs: Long?,
        apps: List<InstalledApp>,
        allowed: Set<String>,
        calls: Set<String>,
    ): ScreenTimeChange? {
        val current = phaseAt(nowMs, offUntilMs, apps, allowed, calls)

        return (periods.flatMap { listOf(it.startMs, it.endMs) } + listOfNotNull(offUntilMs))
            .filter { it > nowMs }
            .sorted()
            .firstNotNullOfOrNull { ScreenTimeChange.between(current, phaseAt(it, offUntilMs, apps, allowed, calls), it) }
    }

    private fun phaseAt(
        atMs: Long,
        offUntilMs: Long?,
        apps: List<InstalledApp>,
        allowed: Set<String>,
        calls: Set<String>,
    ): ScreenTimeChange.Phase {
        val period = if (offUntilMs != null && atMs < offUntilMs) null else at(atMs)

        return when {
            period == null -> ScreenTimeChange.Phase.FREE
            period.bedtime -> ScreenTimeChange.Phase.BEDTIME
            pausedAt(atMs, apps, allowed, calls).isEmpty() -> ScreenTimeChange.Phase.FREE
            else -> ScreenTimeChange.Phase.DOWNTIME
        }
    }

    /** Every app bedtime pauses; a used-up daily limit pauses the same. */
    fun bedtimePaused(apps: List<InstalledApp>, allowed: Set<String>): Set<String> =
        InstalledApp.pausable(apps) - allowed - bedtimeApps

    fun toJson(): JSONObject =
        JSONObject()
            .put(VERSION, version)
            .put(PERIODS, JSONArray(periods.map { it.toJson() }))
            .put(BEDTIME_APPS, JSONArray(bedtimeApps.sorted()))

    companion object {
        /** The version a box from before slice 4 implies: no screen time. */
        const val NONE = "none"

        /** Nothing paused, ever: before the first answer, or from an older box. */
        val EMPTY = TimePlan(NONE, emptyList(), emptySet())

        private const val MAX_VERSION = 64

        private const val VERSION = "version"
        private const val PERIODS = "periods"
        private const val BEDTIME_APPS = "bedtime_apps"
        private const val START = "start"
        private const val END = "end"
        private const val BEDTIME = "bedtime"
        private const val APPS = "apps"
        private const val ONLY = "only"

        /** Throws IllegalArgumentException for an answer that isn't a plan. */
        fun from(json: JSONObject): TimePlan {
            val periods = json.getJSONArray(PERIODS)

            return TimePlan(
                version = json.getString(VERSION),
                periods = (0 until periods.length()).map { period(periods.getJSONObject(it)) },
                bedtimeApps = packages(json.getJSONArray(BEDTIME_APPS)),
            )
        }

        private fun period(json: JSONObject): Period =
            Period(
                startMs = moment(json.getString(START)),
                endMs = moment(json.getString(END)),
                bedtime = json.getBoolean(BEDTIME),
                apps = packages(json.getJSONArray(APPS)),
                only = json.optJSONArray(ONLY)?.let { packages(it) },
            )

        private fun moment(text: String): Long =
            try {
                Instant.parse(text).toEpochMilli()
            } catch (e: DateTimeParseException) {
                throw IllegalArgumentException("bad moment", e)
            }

        private fun packages(array: JSONArray): Set<String> =
            (0 until array.length()).map { array.getString(it) }.toSet()
    }
}
