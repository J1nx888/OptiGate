package org.optigate.app.spike

/**
 * How long new media took to be noticed, per wake-up source, from the
 * media log (design note 12.2 #4). Only the first sighting of each item
 * counts, so a sweep that finds what a trigger already logged doesn't.
 */
class LatencyReport(private val log: SpikeLog) {

    fun summary(): String {
        val added = log.lines(SpikeLog.MEDIA).filter { it.optString(Reconciler.KIND) == Reconciler.ADDED }

        val bySource = added.groupBy({ it.getString(Reconciler.SOURCE) }, { it.getLong(Reconciler.LATENCY) })

        val ready = log.lines(SpikeLog.MEDIA).filter { it.optString(Reconciler.KIND) == Reconciler.READY }

        val removed = log.lines(SpikeLog.MEDIA).count { it.optString(Reconciler.KIND) == REMOVED }

        return buildString {
            appendLine("all: ${LatencyStats(added.map { it.getLong(Reconciler.LATENCY) }).summary()}")
            bySource.forEach { (source, delays) -> appendLine("$source: ${LatencyStats(delays).summary()}") }
            appendLine("finished writing: ${LatencyStats(ready.map { it.getLong(Reconciler.LATENCY) }).summary()}")
            appendLine("vanished items: $removed")
        }
    }

    private companion object {
        const val REMOVED = "removed"
    }
}
