package org.optigate.app.device

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import java.net.Inet4Address

/** The Wi-Fi the phone is on, also under the away-from-home tunnel. */
class WifiNetwork(private val context: Context) {

    /**
     * On Wi-Fi that isn't metered (internal #534 step 4b): a hotspot from another
     * phone is mobile data. A VPN's network says which network carries it.
     */
    fun connected(): Boolean {
        val connectivity = context.getSystemService(ConnectivityManager::class.java) ?: return false
        val capabilities = connectivity.getNetworkCapabilities(connectivity.activeNetwork) ?: return false

        return capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) &&
            capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
    }

    /**
     * The phone's own IPv4 address on it, or null off Wi-Fi. The box knows
     * the phone at home by it, whatever MAC it joined with. The tunnel is
     * the active network, so the one under it is looked for.
     */
    @Suppress("DEPRECATION") // allNetworks: its replacement only says it later, through a callback.
    fun address(): String? {
        val connectivity = context.getSystemService(ConnectivityManager::class.java) ?: return null

        return connectivity.allNetworks
            .filter { network ->
                val capabilities = connectivity.getNetworkCapabilities(network)

                capabilities != null &&
                    capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) &&
                    capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
            }
            .flatMap { connectivity.getLinkProperties(it)?.linkAddresses.orEmpty() }
            .map { it.address }
            .filterIsInstance<Inet4Address>()
            .firstOrNull()
            ?.hostAddress
    }
}
