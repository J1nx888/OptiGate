package org.optigate.app.device

import com.wireguard.android.backend.Backend
import com.wireguard.android.backend.Statistics
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.OutsideApps
import org.optigate.app.core.TunnelScope
import org.optigate.app.core.TunnelSettings

/** Which route the running tunnel has, and that asking whether it is up never waits for a start (internal #819). */
class PhoneTunnelTest {

    private val privateKey = "yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk="

    private val settings = TunnelSettings.from(
        JSONObject(
            """{"address": "10.77.0.5", "resolver": "10.77.0.1", "box_public_key": "$privateKey",
                "endpoint": "192.168.1.200:51820", "mtu": 1420, "keepalive_seconds": 25}"""
        )
    )

    private val narrow = TunnelScope.BoxOnly("192.168.1.200")

    /** The tunnel library as PhoneTunnel uses it: a start that fails leaves the tunnel before it. */
    private class FakeBackend : Backend {
        var starts = 0
        var breaks: Exception? = null
        var starting: () -> Unit = {}
        private var state = Tunnel.State.DOWN

        override fun setState(tunnel: Tunnel, wanted: Tunnel.State, config: Config?): Tunnel.State {
            starting()
            breaks?.let { throw it }
            starts += 1
            state = wanted
            tunnel.onStateChange(wanted)

            return wanted
        }

        override fun getState(tunnel: Tunnel): Tunnel.State = state

        override fun getRunningTunnelNames(): Set<String> = emptySet()

        override fun getStatistics(tunnel: Tunnel): Statistics = throw UnsupportedOperationException()

        override fun getVersion(): String = "0"

        override fun isAlwaysOn(): Boolean = true

        override fun isLockdownEnabled(): Boolean = true
    }

    private val backend = FakeBackend()

    private val outside = mutableSetOf<String>()

    private val tunnel = PhoneTunnel(backend, { privateKey }, OutsideApps { it in outside })

    @Test
    fun aTunnelWithTheWantedRouteIsLeftAlone() {
        tunnel.up(settings)
        tunnel.up(settings)

        assertEquals(1, backend.starts)
        assertTrue(tunnel.isUp())
        assertTrue(tunnel.carries(TunnelScope.Everything))
        assertFalse(tunnel.carries(narrow))
    }

    @Test
    fun aStartThatFailsLeavesTheRouteItHad() {
        tunnel.up(settings, narrow)

        backend.breaks = Exception("the VPN service didn't start")
        assertThrows(Exception::class.java) { tunnel.up(settings) }

        assertTrue(tunnel.isUp())
        assertTrue(tunnel.carries(narrow))
        assertFalse("the bypass ended, but its route is still there", tunnel.carries(TunnelScope.Everything))
    }

    @Test
    fun anAppThatSkipsTheTunnelSinceItsStartCountsAsAnotherRoute() {
        tunnel.up(settings)
        outside += OutsideApps.ANDROID_AUTO

        assertFalse(tunnel.carries(TunnelScope.Everything))
    }

    @Test
    fun aTunnelThatIsDownCarriesNothing() {
        assertFalse(tunnel.carries(TunnelScope.Everything))

        tunnel.up(settings)
        tunnel.down()

        assertFalse(tunnel.isUp())
        assertFalse(tunnel.carries(TunnelScope.Everything))
    }

    @Test
    fun askingWhetherItIsUpNeverWaitsForAStart() {
        val starting = CountDownLatch(1)
        val go = CountDownLatch(1)
        backend.starting = {
            starting.countDown()
            go.await()
        }

        val start = thread { tunnel.up(settings) }
        starting.await()

        val asked = CountDownLatch(1)
        thread(isDaemon = true) {
            tunnel.isUp()
            asked.countDown()
        }
        val answered = asked.await(2, TimeUnit.SECONDS)

        go.countDown()
        start.join()
        assertTrue("opening the app waited for the tunnel to start", answered)
        assertTrue(tunnel.isUp())
    }
}
