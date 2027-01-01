package org.optigate.app.device

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.util.Log
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Hears apps being installed and removed while the app's process runs
 * (Android no longer delivers these to receivers in the manifest). A new
 * app is held back at once, for approval, bedtime, limits or a parent's
 * pause or lock, then the box
 * hears about it on a report.
 */
class PackageChanges(
    private val context: Context,
    private val enforcement: ScheduledExecutorService,
    private val approvals: InstallApprovals,
    private val screenTime: ScreenTime,
    private val limits: Limits,
    private val parentHold: ParentHold,
    private val schedule: ReportSchedule,
    private val changes: PhoneChanges,
) {

    private val started = AtomicBoolean(false)

    fun start() {
        if (!started.compareAndSet(false, true)) {
            return
        }

        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_PACKAGE_ADDED)
            addAction(Intent.ACTION_PACKAGE_REMOVED)
            addDataScheme(PACKAGE_SCHEME)
        }

        // System broadcasts still reach a receiver that isn't exported.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.registerReceiver(Changes(), filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            context.registerReceiver(Changes(), filter)
        }
    }

    private fun applySafely() {
        try {
            changes.holding {
                approvals.apply()
                screenTime.apply(System.currentTimeMillis())
                limits.apply(System.currentTimeMillis())
                parentHold.apply()
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "holding back a new app failed", e)
        }
    }

    private inner class Changes : BroadcastReceiver() {

        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action == Intent.ACTION_PACKAGE_ADDED) {
                enforcement.execute { applySafely() }
            }

            schedule.reportSoon()
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val PACKAGE_SCHEME = "package"
    }
}
