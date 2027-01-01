package org.optigate.app.device

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.os.PowerManager
import android.util.Log
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Recounts the day's time every minute while the screen is on, and as
 * soon as it comes on, so a limit pauses apps on time and a new day
 * brings them back. With the screen off no app is in use.
 */
class LimitSchedule(
    private val context: Context,
    private val enforcement: ScheduledExecutorService,
    private val recount: Runnable,
) {

    private val power = context.getSystemService(PowerManager::class.java)

    private val started = AtomicBoolean(false)

    fun start() {
        if (!started.compareAndSet(false, true)) {
            return
        }

        enforcement.scheduleWithFixedDelay(Runnable { tick() }, INTERVAL_SECONDS, INTERVAL_SECONDS, TimeUnit.SECONDS)

        // Android delivers the screen turning on only to receivers registered while running.
        val filter = IntentFilter(Intent.ACTION_SCREEN_ON)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.registerReceiver(ScreenOn(), filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            context.registerReceiver(ScreenOn(), filter)
        }
    }

    private fun tick() {
        if (power.isInteractive) {
            recountSafely()
        }
    }

    /** A task that throws would stop the fixed-delay timer for good. */
    private fun recountSafely() {
        try {
            recount.run()
        } catch (e: RuntimeException) {
            Log.w(TAG, "recounting limits failed", e)
        }
    }

    private inner class ScreenOn : BroadcastReceiver() {

        override fun onReceive(context: Context, intent: Intent) {
            enforcement.execute { recountSafely() }
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val INTERVAL_SECONDS = 60L
    }
}
