package org.optigate.app.device

import android.Manifest
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.location.LocationManager
import android.os.UserManager
import org.optigate.app.AdminReceiver

/**
 * What the device owner sets for location sharing (internal #532): the app's
 * location permissions, granted only while sharing is on so the app can't
 * see the phone's location otherwise, and Location locked on.
 */
class LocationControl(context: Context) {

    private val manager = context.getSystemService(DevicePolicyManager::class.java)

    private val location = context.getSystemService(LocationManager::class.java)

    private val admin = ComponentName(context, AdminReceiver::class.java)

    private val grants = OwnerGrants(context, PERMISSIONS)

    /** True when Android granted every permission sharing needs. */
    fun allow(): Boolean = grants.allow()

    fun deny() {
        grants.deny()
    }

    fun permissions(): List<String> = grants.permissions()

    fun allowed(): Boolean = grants.allowed()

    /** Location on, and the child can't turn it off. */
    fun lockOn() {
        manager.setLocationEnabled(admin, true)
        manager.addUserRestriction(admin, UserManager.DISALLOW_CONFIG_LOCATION)
    }

    /** The child may change Location again; it stays as it is. */
    fun unlock() {
        manager.clearUserRestriction(admin, UserManager.DISALLOW_CONFIG_LOCATION)
    }

    fun enabled(): Boolean = location.isLocationEnabled

    private companion object {
        /** Background location only once the foreground ones are granted. */
        val PERMISSIONS = listOf(
            Manifest.permission.ACCESS_COARSE_LOCATION,
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_BACKGROUND_LOCATION,
        )
    }
}
