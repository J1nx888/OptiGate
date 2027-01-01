package org.optigate.app.device

import android.util.Log
import com.wireguard.android.backend.Backend
import com.wireguard.android.backend.BackendException
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import org.optigate.app.core.OutsideApps
import org.optigate.app.core.TunnelScope
import org.optigate.app.core.TunnelSettings

/** The phone's one tunnel to the box, through the built-in tunnel library. */
class PhoneTunnel(
    private val backend: Backend,
    private val privateKey: () -> String,
    private val outside: OutsideApps,
) {

    private val tunnel = Named()

    /** What the running tunnel routes, where and without which apps: only this process starts it, through restart(). */
    private var running: Route? = null

    /**
     * Leaves a running tunnel with the same route alone: always-on may have
     * started it already. Another restarts it.
     */
    @Synchronized
    fun up(settings: TunnelSettings, wanted: TunnelScope = TunnelScope.Everything) {
        if (isUp() && running == route(settings, wanted)) {
            return
        }

        restart(settings, wanted)
    }

    /** Whether the running tunnel carries what is `wanted` past the same apps; at which endpoint is EndpointSearch's part. */
    @Synchronized
    fun carries(wanted: TunnelScope): Boolean =
        isUp() && running?.let { it.scope == wanted && it.outside == outside.present() } ?: false

    /**
     * Starts it whether or not it runs: a name's address is looked up again.
     * One that can't be looked up now leaves it as it was, for the next
     * failed check-in to try again (core/EndpointSearch.kt).
     */
    @Synchronized
    fun restart(settings: TunnelSettings, wanted: TunnelScope) {
        val route = route(settings, wanted)
        val text = settings.configText(privateKey(), route.scope, route.outside)
        val config = Config.parse(text.byteInputStream())

        try {
            backend.setState(tunnel, Tunnel.State.UP, config)
            running = route
        } catch (e: BackendException) {
            if (e.reason != BackendException.Reason.DNS_RESOLUTION_FAILURE) {
                throw e
            }

            Log.w(TAG, "the box's name can't be looked up", e)
        }
    }

    /** When the box last answered the running tunnel, or null: not since it was started. */
    @Synchronized
    fun lastHandshakeMs(): Long? {
        val statistics = backend.getStatistics(tunnel)

        return statistics.peers().mapNotNull { statistics.peer(it)?.latestHandshakeEpochMillis }.maxOrNull()?.takeIf { it > 0 }
    }

    /** The bytes it received since it was started, or null while it is down. */
    @Synchronized
    fun received(): Long? = if (isUp()) backend.getStatistics(tunnel).totalRx() else null

    @Synchronized
    fun down() {
        backend.setState(tunnel, Tunnel.State.DOWN, null)
        running = null
    }

    /**
     * Never waits: a start holds the lock for seconds, and Android starts
     * the VPN service it waits for on the main thread, which asks this
     * whenever the app is opened (internal #819).
     */
    fun isUp(): Boolean = tunnel.up

    private fun route(settings: TunnelSettings, wanted: TunnelScope): Route =
        Route(wanted, settings.endpoints.current, outside.present())

    private data class Route(val scope: TunnelScope, val endpoint: String, val outside: Set<String>)

    private class Named : Tunnel {

        /** As the library last said, from whichever thread. */
        @Volatile
        var up = false
            private set

        override fun getName(): String = NAME

        override fun onStateChange(newState: Tunnel.State) {
            up = newState == Tunnel.State.UP
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val NAME = "optigate"
    }
}
