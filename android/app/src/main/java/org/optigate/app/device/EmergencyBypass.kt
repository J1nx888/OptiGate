package org.optigate.app.device

import org.optigate.app.core.Bypass
import org.optigate.app.core.TunnelScope
import org.optigate.app.core.UnlockCode

/**
 * The emergency bypass: when the box is down, a parent with a code lifts
 * the VPN's lockdown and narrows the tunnel to the box's two addresses, so
 * the phone has internet through a backup filter while check-ins keep
 * looking for the box. Private DNS is locked to Automatic meanwhile, so the
 * backup filter can't be stepped around in Settings. It ends when the box answers (until-back), at its
 * time (its own alarm, with or without the box), when a parent ends it on
 * the phone, or when a parent asks on the dashboard. Every start and end
 * goes in the phone's log and, from there, in the next heartbeat. Its
 * alarm runs on the enforcement thread and check-ins on the work thread, so
 * its changes are one at a time (internal #463).
 */
class EmergencyBypass(
    private val store: BypassStore,
    private val policy: PhonePolicy,
    private val tunnel: PhoneTunnel,
    private val alarm: WakeAlarm,
    private val wallClock: () -> Long,
    private val changed: () -> Unit,
) {

    fun current(): Bypass? = store.history().current()

    fun recent(): List<Bypass> = store.history().recent()

    /** For `forMs` from now; null: until the box answers again. */
    @Synchronized
    fun start(enrolment: Enrolment, forMs: Long?, code: UnlockCode) {
        val nowMs = wallClock()

        store.save(store.history().started(Bypass(nowMs, forMs?.let { nowMs + it }, code)))
        connectAndTell(enrolment)
    }

    @Synchronized
    fun end(enrolment: Enrolment, how: Bypass.Ending) {
        if (current() == null) {
            return
        }

        store.save(store.history().ended(wallClock(), how))
        connectAndTell(enrolment)
    }

    /** The check-in after a change starts the tunnel again if it couldn't be started here (EndpointSearch). */
    private fun connectAndTell(enrolment: Enrolment) {
        try {
            connect(enrolment)
        } finally {
            changed()
        }
    }

    /**
     * The VPN and tunnel as the bypass has them, and its alarm: on every
     * start, after a change and at the alarm. Always-on comes first, as
     * Android wants it before the tunnel starts; while lockdown is back on
     * and the tunnel still narrow, the phone is briefly offline, never open.
     */
    @Synchronized
    fun connect(enrolment: Enrolment) {
        val bypass = current()

        if (bypass == null) {
            alarm.cancel()
            policy.keepVpnOn(lockdown = true)
            policy.unlockPrivateDns()
            tunnel.up(enrolment.tunnel, TunnelScope.Everything)
            return
        }

        policy.lockPrivateDns()
        policy.keepVpnOn(lockdown = false)

        // Before the tunnel, whose start can fail: a timed bypass ends in any case.
        val untilMs = bypass.untilMs

        if (untilMs == null) {
            alarm.cancel()
        } else {
            alarm.at(untilMs)
        }

        tunnel.up(enrolment.tunnel, TunnelScope.BoxOnly(enrolment.address))
    }

    /** Always-on started the VPN service without the app: only the tunnel, as the bypass has it. */
    @Synchronized
    fun tunnelUp(enrolment: Enrolment) {
        tunnel.up(enrolment.tunnel, scope(enrolment))
    }

    /** The phone looks for the box at another endpoint: the tunnel starts again, as the bypass has it. */
    @Synchronized
    fun restartTunnel(enrolment: Enrolment) {
        tunnel.restart(enrolment.tunnel, scope(enrolment))
    }

    /** Whether the running tunnel is as the bypass, or its end, wants it. */
    @Synchronized
    fun tunnelCarriesWanted(enrolment: Enrolment): Boolean = tunnel.carries(scope(enrolment))

    private fun scope(enrolment: Enrolment): TunnelScope =
        if (current() == null) TunnelScope.Everything else TunnelScope.BoxOnly(enrolment.address)

    /** On every start and at the alarm: a timed bypass whose time is up ends, whether or not the box answers. */
    @Synchronized
    fun apply(enrolment: Enrolment) {
        if (current()?.dueAt(wallClock()) == true) {
            end(enrolment, Bypass.Ending.TIME_UP)
        } else {
            connect(enrolment)
        }
    }

    /** A heartbeat reached the box: an until-back bypass ends, and so does one a parent ended on the dashboard. */
    @Synchronized
    fun boxAnswered(enrolment: Enrolment, endAsked: Boolean) {
        val bypass = current() ?: return

        when {
            endAsked -> end(enrolment, Bypass.Ending.FROM_DASHBOARD)
            bypass.untilBack() -> end(enrolment, Bypass.Ending.BOX_BACK)
        }
    }

    /** Management is removed: PhonePolicy.release lifts the VPN itself. */
    @Synchronized
    fun lift() {
        store.save(store.history().ended(wallClock(), Bypass.Ending.REMOVED))
        alarm.cancel()
    }
}
