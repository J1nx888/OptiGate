package org.optigate.app.core

/**
 * The time each app was open between two moments, from Android's usage
 * events. An app is open from its first activity resuming until its last
 * one pauses, or the screen goes off. Time outside the window is cut off.
 */
class ForegroundTime(private val startMs: Long, private val endMs: Long) {

    init {
        require(startMs <= endMs) { "the window ends before it starts" }
    }

    /** One usage event, reduced to what counting needs. */
    class Event(val kind: Kind, val packageName: String, val className: String, val timeMs: Long) {

        enum class Kind {
            OPENED,
            CLOSED,
            SCREEN_OFF,
        }
    }

    /** Milliseconds open per app; apps never open in the window are left out. */
    fun of(events: List<Event>): Map<String, Long> {
        val counted = events
            .filter { it.timeMs <= endMs }
            .sortedBy { it.timeMs }
            .fold(Tally(emptyMap(), emptyMap())) { tally, event -> tally.after(event) }
            .closeAll(endMs)

        return counted.totals.filterValues { it > 0 }
    }

    private class Open(val sinceMs: Long, val classes: Set<String>)

    /** The apps open now and the time each has counted so far. */
    private inner class Tally(val open: Map<String, Open>, val totals: Map<String, Long>) {

        fun after(event: Event): Tally =
            when (event.kind) {
                Event.Kind.OPENED -> opened(event)
                Event.Kind.CLOSED -> closed(event)
                Event.Kind.SCREEN_OFF -> closeAll(event.timeMs)
            }

        fun closeAll(atMs: Long): Tally =
            Tally(emptyMap(), open.entries.fold(totals) { sums, (app, since) -> add(sums, app, since.sinceMs, atMs) })

        private fun opened(event: Event): Tally {
            val now = open[event.packageName]
            val next = if (now == null) Open(event.timeMs, setOf(event.className)) else Open(now.sinceMs, now.classes + event.className)

            return Tally(open + (event.packageName to next), totals)
        }

        private fun closed(event: Event): Tally {
            val now = open[event.packageName] ?: return this
            val left = now.classes - event.className

            return if (left.isEmpty()) {
                Tally(open - event.packageName, add(totals, event.packageName, now.sinceMs, event.timeMs))
            } else {
                Tally(open + (event.packageName to Open(now.sinceMs, left)), totals)
            }
        }

        private fun add(sums: Map<String, Long>, app: String, fromMs: Long, toMs: Long): Map<String, Long> {
            val inside = minOf(toMs, endMs) - maxOf(fromMs, startMs)

            return if (inside > 0) sums + (app to (sums[app] ?: 0L) + inside) else sums
        }
    }
}
