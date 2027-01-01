package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Test

/** When a failed held connection means the tunnel is stuck. */
class TunnelWatchTest {

    private val handshakeAnswer = 92L

    private var awakeMs = 0L
    private var received: Long? = 5_000
    private var stuck = 0

    private val watch = TunnelWatch({ received }, { awakeMs }, { stuck += 1 })

    private fun failAfter(seconds: Long, heard: Long = 0) {
        awakeMs += seconds * 1_000
        received = received?.plus(heard)
        watch.requestFailed()
    }

    @Test
    fun nothingHeardBetweenTwoFailuresIsAStuckTunnel() {
        failAfter(60)
        assertEquals(0, stuck)

        failAfter(25)
        assertEquals(1, stuck)

        failAfter(40)
        assertEquals("for as long as it is", 2, stuck)
    }

    @Test
    fun aBoxWhoseTunnelStillAnswersIsNotAStuckTunnel() {
        repeat(5) { failAfter(60, heard = handshakeAnswer) }

        assertEquals(0, stuck)
    }

    @Test
    fun aFailureLongAgoSaysNothing() {
        failAfter(60)
        failAfter(6 * 60 * 60, heard = 900_000)
        assertEquals(0, stuck)

        failAfter(25)
        assertEquals(1, stuck)
    }

    @Test
    fun failuresInQuickSuccessionGiveTheBoxTimeToAnswer() {
        repeat(3) { failAfter(6) }

        assertEquals(0, stuck)
    }

    @Test
    fun aTunnelTakenDownIsNotStuck() {
        received = null
        repeat(3) { failAfter(60) }

        assertEquals(0, stuck)
    }

    @Test
    fun aTunnelStartedAgainGetsItsOwnTime() {
        failAfter(60)
        received = 0

        failAfter(25)
        assertEquals(0, stuck)

        failAfter(40)
        assertEquals(1, stuck)
    }
}
