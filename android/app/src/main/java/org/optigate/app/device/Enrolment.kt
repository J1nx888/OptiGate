package org.optigate.app.device

import org.optigate.app.core.BoxPolicy
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.TunnelEndpoints
import org.optigate.app.core.TunnelSettings

/** What the app keeps about the box it is enrolled with. */
class Enrolment(
    val host: String,
    val address: String,
    val ca: CaCertificate,
    val tunnel: TunnelSettings,
    val policyVersion: Int,
    val setupFinished: Boolean,
) {

    init {
        require(host.isNotEmpty() && address.isNotEmpty()) { "no box" }
        require(policyVersion >= 0) { "negative policy version" }
    }

    /** Where the box answers: on the home network, and in the tunnel should that address be gone. */
    fun addresses(): List<String> = listOf(address, tunnel.resolver).distinct()

    /** As `policy` says it is now; this one when nothing changed. */
    fun following(policy: BoxPolicy): Enrolment {
        val newHost = policy.box?.host ?: host
        val newAddress = policy.box?.address ?: address

        if (policy.version == policyVersion && newHost == host && newAddress == address) {
            return this
        }

        return Enrolment(newHost, newAddress, ca, tunnel, policy.version, setupFinished)
    }

    fun withSetupFinished(finished: Boolean): Enrolment =
        Enrolment(host, address, ca, tunnel, policyVersion, finished)

    fun withEndpoints(endpoints: TunnelEndpoints): Enrolment =
        Enrolment(host, address, ca, tunnel.withEndpoints(endpoints), policyVersion, setupFinished)

    fun withCa(renewed: CaCertificate): Enrolment =
        Enrolment(host, address, renewed, tunnel, policyVersion, setupFinished)
}
