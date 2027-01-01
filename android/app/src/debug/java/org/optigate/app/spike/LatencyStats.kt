package org.optigate.app.spike

/** Delays in milliseconds, summarised as nearest-rank percentiles. */
class LatencyStats(valuesMs: List<Long>) {

    private val sorted: List<Long> = valuesMs.sorted()

    init {
        require(sorted.all { it >= 0 }) { "negative latency" }
    }

    val count: Int = sorted.size

    /** The value at percentile `percent` (1 to 100), or null with no values. */
    fun percentile(percent: Int): Long? {
        require(percent in 1..FULL) { "percentile out of range: $percent" }

        if (sorted.isEmpty()) {
            return null
        }

        val rank = (percent * sorted.size + FULL - 1) / FULL

        return sorted[rank - 1]
    }

    fun summary(): String =
        if (count == 0) {
            "no values"
        } else {
            "n=$count p50=${percentile(MEDIAN)}ms p95=${percentile(P95)}ms p99=${percentile(P99)}ms max=${sorted.last()}ms"
        }

    private companion object {
        const val FULL = 100
        const val MEDIAN = 50
        const val P95 = 95
        const val P99 = 99
    }
}
