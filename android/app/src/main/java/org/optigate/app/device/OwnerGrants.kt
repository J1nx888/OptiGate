package org.optigate.app.device

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import org.optigate.app.AdminReceiver

/**
 * Runtime permissions the device owner sets for this app: a grant it sets
 * is locked, so the child can't revoke it. Location, media and text access
 * each hold their own list.
 */
class OwnerGrants(private val context: Context, private val permissions: List<String>) {

    private val manager = context.getSystemService(DevicePolicyManager::class.java)

    private val admin = ComponentName(context, AdminReceiver::class.java)

    private val packageName = context.packageName

    /** True when Android granted every one. */
    fun allow(): Boolean = permissions.all { set(it, DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED) }

    fun deny() {
        permissions.reversed().forEach { set(it, DevicePolicyManager.PERMISSION_GRANT_STATE_DENIED) }
    }

    fun permissions(): List<String> = permissions

    /** Every one granted as the device owner set it. */
    fun allowed(): Boolean =
        permissions.all {
            manager.getPermissionGrantState(admin, packageName, it) == DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED
        }

    /** Every one granted both as the device owner set it and as Android has it for this app. */
    fun granted(): Boolean =
        allowed() && permissions.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    private fun set(permission: String, state: Int): Boolean =
        manager.setPermissionGrantState(admin, packageName, permission, state)
}
