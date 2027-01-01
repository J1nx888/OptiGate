package org.optigate.app.device

import java.net.InetAddress
import java.net.UnknownHostException
import okhttp3.Dns

/**
 * Sends the box's name to one of its addresses without asking DNS: TLS
 * names the box (kids-tls refuses a handshake without it), the packets go
 * to `address`.
 */
class BoxAddress(private val host: String, address: String) : Dns {

    private val resolved: InetAddress = InetAddress.getByName(address)

    override fun lookup(hostname: String): List<InetAddress> {
        if (hostname != host) {
            throw UnknownHostException("not the box: $hostname")
        }

        return listOf(resolved)
    }
}
