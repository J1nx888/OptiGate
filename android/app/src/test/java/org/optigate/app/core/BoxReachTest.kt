package org.optigate.app.core

import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Test

/** The box's home address may be gone while its tunnel address answers (internal #819). */
class BoxReachTest {

    private val home = "192.168.1.200"
    private val inTunnel = "10.77.0.1"
    private val both = listOf(home, inTunnel)

    private val tried = mutableListOf<String>()

    private val reach = BoxReach()

    private fun send(answering: Set<String>): String =
        reach.first(both) { address ->
            tried += address

            if (address !in answering) {
                throw BoxReach.Unreached(IOException("no answer at $address"))
            }

            address
        }

    @Test
    fun theHomeAddressComesFirst() {
        assertEquals(home, send(setOf(home, inTunnel)))
        assertEquals(listOf(home), tried)
    }

    @Test
    fun aDeadHomeAddressIsWaitedForOnlyOnce() {
        send(setOf(inTunnel))
        assertEquals(both, tried)

        tried.clear()
        send(setOf(inTunnel))
        assertEquals(listOf(inTunnel), tried)
    }

    @Test
    fun theHomeAddressIsTriedAgainOnceTheOtherStopsAnswering() {
        send(setOf(inTunnel))
        tried.clear()

        send(setOf(home))
        assertEquals(listOf(inTunnel, home), tried)

        tried.clear()
        send(setOf(home))
        assertEquals(listOf(home), tried)
    }

    @Test
    fun aRequestThatWasSentIsNeverSentAgain() {
        for (failure in listOf(IOException("the answer was lost"), BoxError(401, "managed.replayed", "Received."))) {
            tried.clear()

            val thrown = assertThrows(Exception::class.java) {
                reach.first(both) { address ->
                    tried += address
                    throw failure
                }
            }

            assertSame(failure, thrown)
            assertEquals(listOf(home), tried)
        }
    }

    @Test
    fun whenNeitherAnswersTheFirstSaysWhy() {
        val thrown = assertThrows(IOException::class.java) { send(emptySet()) }

        assertEquals("no answer at $home", thrown.message)
    }
}
