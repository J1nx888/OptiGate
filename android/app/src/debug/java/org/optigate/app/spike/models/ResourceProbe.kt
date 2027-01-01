package org.optigate.app.spike.models

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.Debug

/**
 * The app's memory (proportional set size) and the battery's charge
 * counter, read before and after a model's run. The charge counter only
 * means something unplugged, so each reading says whether it was plugged in.
 */
class ResourceProbe(private val context: Context) {

    private val battery = context.getSystemService(BatteryManager::class.java)

    fun memoryMb(): Long = Debug.getPss() / KB_PER_MB

    fun chargeMicroAh(): Long = battery.getLongProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER)

    fun pluggedIn(): Boolean {
        val status = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))

        return (status?.getIntExtra(BatteryManager.EXTRA_PLUGGED, UNPLUGGED) ?: UNPLUGGED) != UNPLUGGED
    }

    private companion object {
        const val KB_PER_MB = 1024L
        const val UNPLUGGED = 0
    }
}
