package org.optigate.app.core

/**
 * What goes through the tunnel: everything, as protection has it, or
 * only the box's home address and its address in the tunnel during an
 * emergency bypass, so check-ins still find the box when it comes back
 * while the rest leaves directly.
 */
sealed class TunnelScope {

    /** `boxResolver` is the box's address in the tunnel. */
    abstract fun allowedIps(boxResolver: String): String

    /** The resolvers the phone asks: the box's, or the backup filter's. */
    abstract fun dns(boxResolver: String): String

    object Everything : TunnelScope() {

        // ::/0 sends IPv6 into the tunnel, where the box drops it.
        override fun allowedIps(boxResolver: String): String = "0.0.0.0/0, ::/0"

        override fun dns(boxResolver: String): String = boxResolver
    }

    data class BoxOnly(private val boxAddress: String) : TunnelScope() {

        init {
            require(EnrolmentCode.IPV4.matches(boxAddress)) { "bad box address" }
        }

        override fun allowedIps(boxResolver: String): String =
            setOf(boxAddress, boxResolver).joinToString { "$it/$ONE_ADDRESS" }

        // Outside the tunnel's routes, so these go out directly.
        override fun dns(boxResolver: String): String = BACKUP_RESOLVERS

        private companion object {
            const val ONE_ADDRESS = 32

            /** Cloudflare for Families: blocks malware and adult sites (owner's choice, 2026-12-10). */
            const val BACKUP_RESOLVERS = "1.1.1.3, 1.0.0.3"
        }
    }
}
