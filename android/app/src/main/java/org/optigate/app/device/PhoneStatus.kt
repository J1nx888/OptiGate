package org.optigate.app.device

import android.app.ActivityManager
import android.app.admin.DevicePolicyManager
import android.content.Context
import android.os.BatteryManager
import android.os.PowerManager
import android.os.SystemClock

/** The battery and uptime readings a heartbeat carries. */
class PhoneStatus(context: Context) {

    private val battery = context.getSystemService(BatteryManager::class.java)

    private val power = context.getSystemService(PowerManager::class.java)

    private val activities = context.getSystemService(ActivityManager::class.java)

    private val devicePolicy = context.getSystemService(DevicePolicyManager::class.java)

    private val packageName = context.packageName

    fun batteryPercent(): Int =
        battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY).coerceIn(EMPTY, FULL)

    /**
     * Battery is Unrestricted for the app, as Settings shows it (internal #446):
     * not Restricted, and either off battery optimization or the device
     * owner, which Settings always shows as Unrestricted though it isn't
     * on the optimization exemption list.
     */
    fun batteryUnrestricted(): Boolean =
        !activities.isBackgroundRestricted && (dozeExempt() || devicePolicy.isDeviceOwnerApp(packageName))

    /** Off battery optimization, so deep sleep doesn't hold back its reports (internal #445). */
    fun dozeExempt(): Boolean = power.isIgnoringBatteryOptimizations(packageName)

    fun uptimeSeconds(): Long = SystemClock.elapsedRealtime() / MS_PER_SECOND

    private companion object {
        const val EMPTY = 0
        const val FULL = 100
        const val MS_PER_SECOND = 1000L
    }
}
