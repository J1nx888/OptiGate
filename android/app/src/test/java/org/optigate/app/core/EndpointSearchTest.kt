package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Where the phone finds the box, and how it finds it again when the home address changes. */
class EndpointSearchTest {

    private val old = "203.0.113.7:51820"
    private val new = "203.0.113.99:51820"
    private val home = "192.168.1.200:51820"

    private val minuteMs = 60L * 1000L

    /** A phone whose tunnel connects at `reachable` only, with its work thread's delayed tasks. */
    private inner class FakePhone(var endpoints: TunnelEndpoints?, var reachable: Set<String>) : EndpointLink {
        val started = mutableListOf<String>()
        var up = true
        var ageMs: Long? = null
        var bypass = false
        var carries = true

        /** What a start of the tunnel makes of `carries`; false: it can't start with another route. */
        var routeFollows = true
        var nowMs = 0L
        var found = 0
        var breaks: Exception? = null
        val failures = mutableListOf<Exception>()
        private val waiting = ArrayDeque<Pair<Long, () -> Unit>>()

        val search = EndpointSearch(
            this,
            { nowMs },
            { delayMs, task -> waiting.add(nowMs + delayMs to task) },
            { found += 1 },
            { failures += it },
        )

        override fun endpoints(): TunnelEndpoints? = endpoints

        override fun keep(endpoints: TunnelEndpoints) {
            this.endpoints = endpoints
        }

        override fun use(endpoints: TunnelEndpoints) {
            breaks?.let { throw it }
            keep(endpoints)
            started += endpoints.current
            up = true
            carries = carries || routeFollows
            ageMs = if (endpoints.current in reachable) 0L else null
        }

        override fun tunnelUp(): Boolean = up

        override fun carriesWanted(): Boolean = carries

        override fun handshakeAgeMs(): Long? = ageMs

        override fun bypassed(): Boolean = bypass

        fun runOne() {
            val (atMs, task) = waiting.removeFirst()
            nowMs = maxOf(nowMs, atMs)
            task()
        }

        fun runAll() {
            while (waiting.isNotEmpty()) {
                runOne()
            }
        }
    }

    private fun phone(reachable: Set<String>, current: String = old): FakePhone =
        FakePhone(TunnelEndpoints(current, listOf(old, home)), reachable)

    @Test
    fun aPhoneBackHomeFindsTheBoxAtItsHomeAddress() {
        val phone = phone(setOf(home))

        phone.search.noAnswer()
        phone.runAll()

        assertEquals(listOf(old, home), phone.started)
        assertEquals(home, phone.endpoints?.current)
        assertEquals(1, phone.found)
    }

    @Test
    fun thenItMovesToTheAddressTheBoxNowOffers() {
        val phone = phone(setOf(home, new))
        phone.search.noAnswer()
        phone.runAll()

        phone.search.offered(listOf(new, home))
        phone.runAll()

        assertEquals(TunnelEndpoints(new, listOf(new, home), null), phone.endpoints)
        assertEquals(2, phone.found)
    }

    @Test
    fun aWrongNewAddressNeverStrandsThePhone() {
        val phone = phone(setOf(old))

        phone.search.offered(listOf(new, home))
        phone.runAll()

        assertEquals(listOf(new, home, old), phone.started)
        assertEquals(old, phone.endpoints?.current)

        phone.started.clear()
        phone.search.offered(listOf(new, home))
        phone.runAll()
        assertTrue("the same offer doesn't move it again", phone.started.isEmpty())
    }

    @Test
    fun aBoxThatIsDownLeavesThePhoneAtItsFirstEndpoint() {
        val phone = phone(emptySet(), current = home)

        phone.search.noAnswer()
        phone.runAll()

        assertEquals(listOf(old, home, old), phone.started)
        assertEquals(old, phone.endpoints?.current)
        assertEquals(0, phone.found)
    }

    @Test
    fun aTunnelThatWorksIsLeftAlone() {
        val phone = phone(setOf(old))
        phone.ageMs = 2 * minuteMs

        phone.search.noAnswer()
        assertTrue(phone.started.isEmpty())

        phone.ageMs = 4 * minuteMs
        phone.search.noAnswer()
        assertEquals(listOf(old), phone.started)
    }

    @Test
    fun aPhoneThatLeavesHomeDoesntWaitForTheHomeAddressToGoQuiet() {
        val phone = phone(setOf(old), current = home)
        phone.ageMs = 0L

        phone.search.noAnswer()
        phone.runAll()

        assertEquals(old, phone.endpoints?.current)
        assertEquals(1, phone.found)
    }

    @Test
    fun aClockSetBackDoesntReadAsAWorkingTunnel() {
        val phone = phone(setOf(old))
        phone.ageMs = -minuteMs

        phone.search.noAnswer()

        assertEquals(listOf(old), phone.started)
    }

    @Test
    fun searchesKeepTheirDistanceUntilTheNetworkChanges() {
        val phone = phone(emptySet())
        phone.search.noAnswer()
        phone.runAll()
        phone.started.clear()

        phone.nowMs += 14 * minuteMs
        phone.search.noAnswer()
        assertTrue(phone.started.isEmpty())

        phone.search.networkChanged()
        phone.search.noAnswer()
        assertEquals(listOf(old), phone.started)
    }

    @Test
    fun duringABypassSearchesAreFurtherApart() {
        val phone = phone(emptySet())
        phone.bypass = true
        phone.search.noAnswer()
        phone.runAll()
        phone.started.clear()

        phone.nowMs += 59 * minuteMs
        phone.search.noAnswer()
        assertTrue(phone.started.isEmpty())

        phone.nowMs += 2 * minuteMs
        phone.search.noAnswer()
        assertEquals(listOf(old), phone.started)
    }

    @Test
    fun aStuckTunnelIsStartedAgainThoughItConnectedLately() {
        val phone = phone(setOf(old))
        phone.ageMs = minuteMs

        phone.search.stuck()
        phone.runAll()

        assertEquals(listOf(old), phone.started)
        assertEquals(1, phone.found)
    }

    @Test
    fun aStuckTunnelIsTriedAgainAfterOneTwoAndThenEveryFiveMinutes() {
        val phone = phone(emptySet())
        phone.search.stuck()
        phone.runAll()

        listOf(1, 2, 5, 5).forEach { minutes ->
            phone.started.clear()

            phone.nowMs += minutes * minuteMs - 1
            phone.search.stuck()
            assertTrue("before $minutes minutes", phone.started.isEmpty())

            phone.nowMs += 1
            phone.search.stuck()
            assertEquals("after $minutes minutes", listOf(old), phone.started)
            phone.runAll()
        }
    }

    @Test
    fun aStuckTunnelIsTriedAtOnceOnAnotherNetworkAndSoonAgainAfterTheBoxWasFound() {
        val phone = phone(emptySet())
        repeat(4) {
            phone.search.stuck()
            phone.runAll()
            phone.nowMs += 5 * minuteMs
        }
        phone.search.stuck()
        phone.runAll()
        phone.started.clear()

        phone.search.networkChanged()
        phone.reachable = setOf(old)
        phone.search.stuck()
        phone.runAll()
        assertEquals(listOf(old), phone.started)

        phone.nowMs += minuteMs
        phone.search.stuck()
        assertEquals(listOf(old, old), phone.started)
    }

    @Test
    fun aStuckTunnelIsLeftAloneDuringABypassOrASearch() {
        val phone = phone(emptySet())
        phone.bypass = true
        phone.search.stuck()
        assertTrue(phone.started.isEmpty())

        phone.bypass = false
        phone.search.stuck()
        phone.search.stuck()
        assertEquals(listOf(old), phone.started)
    }

    @Test
    fun aTunnelThatIsDownIsStartedAtOnce() {
        val phone = phone(emptySet())
        phone.search.noAnswer()
        phone.runAll()
        phone.started.clear()
        phone.up = false

        phone.search.noAnswer()

        assertEquals(listOf(old), phone.started)
    }

    @Test
    fun aCheckInThatFailsDuringASearchDoesntStartAnother() {
        val phone = phone(emptySet())

        phone.search.noAnswer()
        phone.search.networkChanged()
        phone.search.noAnswer()
        phone.runAll()

        assertEquals(listOf(old, home, old), phone.started)
    }

    @Test
    fun anOfferDuringASearchReplacesIt() {
        val phone = phone(setOf(new))
        phone.search.noAnswer()

        phone.search.offered(listOf(new, home))
        phone.runAll()

        assertEquals(listOf(old, new), phone.started)
        assertEquals(1, phone.found)
    }

    @Test
    fun aPhoneReleasedDuringASearchStopsLooking() {
        val phone = phone(emptySet())
        phone.search.noAnswer()

        phone.endpoints = null
        phone.runAll()

        assertEquals(listOf(old), phone.started)
        assertEquals(0, phone.found)
    }

    @Test
    fun aSearchThatFailsCanBeStartedAgain() {
        // The tunnel library's own is a checked exception, not a RuntimeException (internal #819).
        for (failure in listOf(Exception("the VPN service didn't start"), IllegalStateException("no tunnel key"))) {
            val phone = phone(setOf(old))
            phone.breaks = failure
            phone.search.noAnswer()
            assertEquals(listOf(failure), phone.failures)

            phone.breaks = null
            phone.search.networkChanged()
            phone.search.noAnswer()
            phone.runAll()

            assertEquals(1, phone.found)
        }
    }

    @Test
    fun aTunnelThatStartsButFailsLaterInTheSearchCanBeSearchedAgain() {
        val phone = phone(setOf(home))
        phone.search.noAnswer()
        phone.breaks = Exception("the VPN service didn't start")
        phone.runAll()

        phone.breaks = null
        phone.search.networkChanged()
        phone.search.noAnswer()
        phone.runAll()

        assertEquals(1, phone.found)
        assertEquals(home, phone.endpoints?.current)
    }

    @Test
    fun aTunnelStillNarrowAfterABypassIsStartedAgainAtTheNextCheckIn() {
        val phone = phone(setOf(old))
        phone.ageMs = 0L
        phone.carries = false

        phone.search.offered(listOf(old, home))
        phone.runAll()

        assertEquals(listOf(old), phone.started)
        assertTrue(phone.carries)

        phone.search.offered(listOf(old, home))
        assertEquals("a tunnel that is right is left alone", listOf(old), phone.started)
    }

    @Test
    fun itIsStartedAgainWhenACheckInFailsToo() {
        val phone = phone(setOf(old))
        phone.ageMs = 0L
        phone.carries = false

        phone.search.noAnswer()
        phone.runAll()

        assertEquals(listOf(old), phone.started)
        assertTrue(phone.carries)
    }

    @Test
    fun aStartThatLeavesTheOldRouteTriesTheNextEndpoint() {
        // The home's name can't be looked up: the tunnel before stays, and it does connect.
        val phone = phone(setOf(old, home))
        phone.carries = false
        phone.routeFollows = false

        phone.search.offered(listOf(old, home))
        phone.runOne()
        assertEquals(listOf(old), phone.started)
        assertEquals(0, phone.found)

        phone.routeFollows = true
        phone.runAll()
        assertEquals(home, phone.started.last())
        assertEquals(1, phone.found)
    }

    @Test
    fun startingItAgainInVainMovesFurtherApart() {
        val phone = phone(setOf(old))
        phone.ageMs = 0L
        phone.carries = false
        phone.breaks = Exception("the VPN service didn't start")

        val triedMs = mutableListOf<Long>()

        repeat(20) {
            val before = phone.failures.size
            phone.search.offered(listOf(old, home))

            if (phone.failures.size > before) {
                triedMs += phone.nowMs / minuteMs
            }

            phone.nowMs += minuteMs
        }

        assertEquals(listOf(0L, 1L, 3L, 8L, 13L, 18L), triedMs)
    }

    @Test
    fun anOlderBoxOffersNothingAndChangesNothing() {
        val known = TunnelEndpoints(old, listOf(old))

        assertSame(known, known.offeredNow(emptyList()))
    }

    @Test
    fun theFirstOfferAfterAnUpdateAddsTheHomeAddressWithoutMoving() {
        val phone = FakePhone(TunnelEndpoints(old, listOf(old)), setOf(old))

        phone.search.offered(listOf(old, home))

        assertTrue(phone.started.isEmpty())
        assertEquals(listOf(old, home), phone.endpoints?.candidates())
    }

    @Test
    fun onlyAHostAndPortIsAnEndpoint() {
        assertTrue(TunnelEndpoints.valid("home.example.net:51820"))

        listOf("", "home.example.net", ":51820", "$old\nAllowedIPs = 0.0.0.0/0", "$old ", "home.example.net:port").forEach {
            assertFalse(it, TunnelEndpoints.valid(it))
            assertThrows(IllegalArgumentException::class.java) { TunnelEndpoints(it, listOf(it)) }
        }
    }

    @Test
    fun endpointsAreKeptWithTheTunnelAndReadBack() {
        val enrolled = TunnelSettings.from(
            JSONObject(
                """{"address": "10.77.0.5", "resolver": "10.77.0.1", "box_public_key": "Qk9YS0VZ",
                    "endpoint": "$old", "mtu": 1420, "keepalive_seconds": 25}"""
            )
        )
        assertEquals(TunnelEndpoints(old, listOf(old)), enrolled.endpoints)

        val moved = enrolled.withEndpoints(TunnelEndpoints(new, listOf(new, home), old))
        assertEquals(moved.endpoints, TunnelSettings.from(JSONObject(moved.toJson().toString())).endpoints)
        assertTrue(moved.configText("K").contains("Endpoint = $new\n"))
        assertEquals("an older app reads the one in use", new, moved.toJson().getString("endpoint"))

        val unmoved = TunnelSettings.from(JSONObject(enrolled.toJson().toString()))
        assertNull(unmoved.endpoints.before)
    }

    @Test
    fun thePolicyNamesTheBoxAsItIsNow() {
        val policy = JSONObject("""{"version": 1, "remove": false}""")
        assertNull("an older box", BoxPolicy.from(policy).box)

        policy.put("box", JSONObject.NULL)
        assertNull("just renamed", BoxPolicy.from(policy).box)

        policy.put("box", JSONObject("""{"host": "Box.Home", "address": "192.168.1.200"}"""))
        assertEquals(BoxPlace("box.home", "192.168.1.200"), BoxPolicy.from(policy).box)

        for (bad in listOf("""{"host": "box.home"}""", """{"host": "box.home", "address": "box.home"}""",
            """{"host": "box home", "address": "192.168.1.200"}""", """{"address": "192.168.1.200"}""")) {
            assertNull(bad, BoxPolicy.from(policy.put("box", JSONObject(bad))).box)
        }
    }

    @Test
    fun thePolicyNamesWhereTheBoxIs() {
        val policy = JSONObject("""{"version": 1, "remove": false}""")
        assertEquals(emptyList<String>(), BoxPolicy.from(policy).endpoints)

        policy.put("endpoints", JSONArray(listOf(new, "not an endpoint", home)))
        assertEquals(listOf(new, home), BoxPolicy.from(policy).endpoints)
    }
}
