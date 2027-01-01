package org.optigate.app.spike

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LatencyStatsTest {

    @Test
    fun noValuesHaveNoPercentile() {
        val stats = LatencyStats(emptyList())

        assertNull(stats.percentile(50))
        assertEquals("no values", stats.summary())
    }

    @Test
    fun percentilesUseTheNearestRank() {
        val stats = LatencyStats((1L..100L).toList().shuffled())

        assertEquals(50L, stats.percentile(50))
        assertEquals(95L, stats.percentile(95))
        assertEquals(100L, stats.percentile(100))
        assertEquals(1L, stats.percentile(1))
    }

    @Test
    fun oneValueIsEveryPercentile() {
        val stats = LatencyStats(listOf(700L))

        assertEquals(700L, stats.percentile(1))
        assertEquals(700L, stats.percentile(99))
    }

    @Test(expected = IllegalArgumentException::class)
    fun aNegativeDelayIsRefused() {
        LatencyStats(listOf(-1L))
    }
}
