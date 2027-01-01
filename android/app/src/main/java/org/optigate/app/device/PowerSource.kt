package org.optigate.app.device

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager

/**
 * Whether the phone is plugged in (internal #534 slice 3e). Plugged, not
 * charging: a phone that holds its battery at 85% to protect it, or is
 * full, stops charging while it stays plugged in all night.
 */
class PowerSource(private val context: Context) {

    fun plugged(): Boolean {
        val battery = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return false

        return battery.getIntExtra(BatteryManager.EXTRA_PLUGGED, UNPLUGGED) != UNPLUGGED
    }

    private companion object {
        const val UNPLUGGED = 0
    }
}
