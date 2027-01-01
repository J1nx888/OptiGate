package org.optigate.app.device

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.util.Log
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Reports soon after the app starts, soon after Wi-Fi or mobile data comes
 * back, and five minutes after the last report through ReportAlarm, which
 * wakes the phone from sleep. With the always-on VPN the phone's default
 * network is the tunnel, which stays up while Wi-Fi drops and returns, so
 * the networks under it are watched instead (internal #513): what a parent did
 * on the phone without signal reaches the box seconds after it's back,
 * not at the next alarm. Reports asked for close together run once.
 *
 * Every report sets the next alarm first, so one that fails still keeps
 * the chain going; once the phone isn't managed, the chain stops.
 */
class ReportSchedule(
    context: Context,
    private val work: ScheduledExecutorService,
    private val reporter: Reporter,
    private val alarm: ReportAlarm,
    private val networkChanged: () -> Unit,
) {

    private val connectivity = context.getSystemService(ConnectivityManager::class.java)

    private val started = AtomicBoolean(false)

    private val waiting = AtomicBoolean(false)

    fun start() {
        if (!started.compareAndSet(false, true)) {
            return
        }

        work.schedule(Runnable { reportSafely(full = false) }, FIRST_DELAY_SECONDS, TimeUnit.SECONDS)
        connectivity.registerNetworkCallback(UNDERLYING, NetworkReturns())
    }

    /** A full report ("Check in now"), on the calling thread, which must be the work thread. */
    fun reportFullyNow() {
        reportSafely(full = true)
    }

    /** The report alarm went off, on the calling thread, which must be the work thread. */
    fun reportDue() {
        reportSafely(full = false)
    }

    fun reportSoon() {
        soon(SETTLE_SECONDS)
    }

    /** The box asked for a check-in now, or a fresh position is ready for it (internal #532). */
    fun reportAtOnce() {
        soon(AT_ONCE_SECONDS)
    }

    /** One report after `delaySeconds`, unless one is already waiting to run. */
    private fun soon(delaySeconds: Long) {
        if (!waiting.compareAndSet(false, true)) {
            return
        }

        work.schedule(
            Runnable {
                waiting.set(false)
                reportSafely(full = false)
            },
            delaySeconds,
            TimeUnit.SECONDS,
        )
    }

    private fun reportSafely(full: Boolean) {
        // Not enrolled, or management removed: stop waking the phone.
        if (reporter.isActive()) {
            alarm.next()
        }

        try {
            reporter.report(full)
        } catch (e: Exception) {
            // Any, the tunnel library's checked one too: what comes after a report must still run.
            Log.w(TAG, "report failed", e)
        }
    }

    /** Wi-Fi or mobile data connected; it may take a few seconds before it carries traffic. */
    private inner class NetworkReturns : ConnectivityManager.NetworkCallback() {

        override fun onAvailable(network: Network) {
            networkChanged()
            soon(RETURN_SECONDS)
        }

        override fun onLost(network: Network) {
            networkChanged()
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val FIRST_DELAY_SECONDS = 10L
        const val SETTLE_SECONDS = 5L
        const val AT_ONCE_SECONDS = 0L
        const val RETURN_SECONDS = 10L

        /** A request's capabilities include "not a VPN" unless removed: only the networks under the tunnel. */
        val UNDERLYING: NetworkRequest = NetworkRequest.Builder()
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
    }
}
