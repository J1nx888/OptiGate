package org.optigate.app.core

import org.json.JSONArray

/**
 * The phone's own log of emergency bypasses, the last started first: at
 * most one is active, and it is that one. In the order they were started,
 * not by their times, which a clock that was wrong for a while turns around
 * (internal #819). Kept on the phone in case the box never
 * comes back; the newest few go in every heartbeat, so the box logs each
 * start and end however many reports were lost.
 */
class BypassHistory(records: List<Bypass>) {

    private val records: List<Bypass> = records.take(KEPT)

    init {
        require(this.records.drop(1).none { it.active() }) { "only the last bypass can be active" }
    }

    fun current(): Bypass? = records.firstOrNull()?.takeIf { it.active() }

    fun recent(): List<Bypass> = records.take(SHOWN)

    fun started(bypass: Bypass): BypassHistory {
        check(current() == null) { "a bypass is already on" }
        require(bypass.active()) { "a new bypass is active" }

        return BypassHistory(listOf(bypass) + records)
    }

    /** The active bypass ended now; unchanged when none is. */
    fun ended(atMs: Long, how: Bypass.Ending): BypassHistory {
        val active = current() ?: return this

        return BypassHistory(listOf(active.ended(atMs, how)) + records.drop(1))
    }

    fun toJson(): JSONArray = JSONArray(records.map { it.toJson() })

    companion object {
        /** Enough for months of rare use; older ones are in the box's Events. */
        private const val KEPT = 20

        /** What a heartbeat carries and Parent options shows. */
        private const val SHOWN = 5

        val EMPTY = BypassHistory(emptyList())

        fun from(array: JSONArray): BypassHistory =
            BypassHistory((0 until array.length()).map { Bypass.from(array.getJSONObject(it)) })
    }
}
