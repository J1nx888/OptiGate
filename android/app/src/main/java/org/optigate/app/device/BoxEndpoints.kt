package org.optigate.app.device

import android.util.Log
import org.optigate.app.core.EndpointLink
import org.optigate.app.core.TunnelEndpoints

/**
 * The phone's tunnel and what it keeps of the box's endpoints, for
 * EndpointSearch. On the work thread, like every change of the enrolment.
 */
class BoxEndpoints(
    private val store: EnrolmentStore,
    private val policy: PhonePolicy,
    private val tunnel: PhoneTunnel,
    private val bypass: EmergencyBypass,
    private val wallClock: () -> Long,
) : EndpointLink {

    override fun endpoints(): TunnelEndpoints? = managed()?.tunnel?.endpoints

    override fun keep(endpoints: TunnelEndpoints) {
        managed()?.let { store.save(it.withEndpoints(endpoints)) }
    }

    override fun use(endpoints: TunnelEndpoints) {
        val enrolment = managed()?.withEndpoints(endpoints) ?: return
        store.save(enrolment)

        Log.i(TAG, "looking for the box at ${endpoints.current}")
        bypass.restartTunnel(enrolment)
    }

    override fun tunnelUp(): Boolean = tunnel.isUp()

    override fun carriesWanted(): Boolean = managed()?.let { bypass.tunnelCarriesWanted(it) } ?: true

    override fun handshakeAgeMs(): Long? = tunnel.lastHandshakeMs()?.let { wallClock() - it }

    override fun bypassed(): Boolean = bypass.current() != null

    private fun managed(): Enrolment? = store.load()?.takeIf { policy.isOwner() }

    private companion object {
        const val TAG = "OptiGate"
    }
}
