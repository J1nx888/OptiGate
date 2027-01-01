package org.optigate.app.spike

import android.Manifest
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.os.Build
import org.optigate.app.AdminReceiver

/**
 * The device-owner grants the scanner (#534) and message monitoring
 * (#535) would need, tried one by one so the spike sees which Android
 * accepts (design note 12.2 #2). Same mechanism as LocationControl.
 */
class SpikeGrants(context: Context) {

    private val manager = context.getSystemService(DevicePolicyManager::class.java)

    private val admin = ComponentName(context, AdminReceiver::class.java)

    private val packageName = context.packageName

    /** Each permission and whether Android accepted the grant. */
    fun grant(): Map<String, Boolean> = set(DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED)

    fun deny(): Map<String, Boolean> = set(DevicePolicyManager.PERMISSION_GRANT_STATE_DENIED)

    /** Hands each permission back to the user, keeping its current state. */
    fun release(): Map<String, Boolean> = set(DevicePolicyManager.PERMISSION_GRANT_STATE_DEFAULT)

    /** Null for each when this app isn't the device owner (the companion package), where Android refuses to answer. */
    fun states(): Map<String, Int?> =
        PERMISSIONS.associateWith {
            if (manager.isDeviceOwnerApp(packageName)) manager.getPermissionGrantState(admin, packageName, it) else null
        }

    private fun set(state: Int): Map<String, Boolean> =
        PERMISSIONS.associateWith {
            try {
                manager.setPermissionGrantState(admin, packageName, it, state)
            } catch (refused: SecurityException) {
                false
            }
        }

    companion object {
        val PERMISSIONS: List<String> = buildList {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                add(Manifest.permission.READ_MEDIA_IMAGES)
                add(Manifest.permission.READ_MEDIA_VIDEO)
            }

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                add(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
            }

            add(Manifest.permission.ACCESS_MEDIA_LOCATION)
            add(Manifest.permission.READ_SMS)
            add(Manifest.permission.RECEIVE_SMS)
            add(Manifest.permission.RECEIVE_MMS)
            add(Manifest.permission.READ_CONTACTS)
        }
    }
}
