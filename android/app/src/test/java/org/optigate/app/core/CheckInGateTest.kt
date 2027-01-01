package org.optigate.app.core

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CheckInGateTest {

    private var nowMs = 1_000L

    private val gate = CheckInGate { nowMs }

    @Test
    fun theFirstCheckInRuns() {
        assertTrue(gate.tryStart())
    }

    @Test
    fun aSecondTapWhileOneRunsIsIgnored() {
        gate.tryStart()

        assertFalse(gate.tryStart())
    }

    @Test
    fun anotherWaitsForTheCooldown() {
        gate.tryStart()
        gate.finish()

        nowMs += 29_000L
        assertFalse(gate.tryStart())

        nowMs += 1_000L
        assertTrue(gate.tryStart())
    }

    @Test
    fun aCheckInStillRunningAfterTheCooldownBlocksAnother() {
        gate.tryStart()

        nowMs += 60_000L

        assertFalse(gate.tryStart())
    }
}
