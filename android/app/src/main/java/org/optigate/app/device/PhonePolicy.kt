package org.optigate.app.device

import android.Manifest
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.os.Build
import android.os.UserManager
import android.provider.Settings
import android.util.Log
import org.optigate.app.AdminReceiver
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.OutsideApps

/**
 * What the app sets as the phone's device owner
 * (the internal design notes, "Policy the app sets"), and
 * lifting all of it again. USB debugging stays locked in a release build,
 * except while `debugWindow` says a parent opened it (internal #549).
 */
class PhonePolicy(
    context: Context,
    private val lockDebugging: Boolean,
    private val debugWindow: DebugGate,
    private val outside: OutsideApps,
) : CaInstaller {

    private val manager = context.getSystemService(DevicePolicyManager::class.java)

    private val admin = ComponentName(context, AdminReceiver::class.java)

    private val packageName = context.packageName

    fun isOwner(): Boolean = manager.isDeviceOwnerApp(packageName)

    /** Everything but the account lock, which waits for the child's account. */
    fun lock() {
        restrictions().forEach { manager.addUserRestriction(admin, it) }

        manager.setUninstallBlocked(admin, packageName, true)
        manager.setUserControlDisabledPackages(admin, listOf(packageName))

        if (lockDebugging && !debugWindow.open()) {
            manager.setGlobalSetting(admin, Settings.Global.ADB_ENABLED, ADB_OFF)
        }

        allowNotices()
        lockClock()
    }

    /** Automatic date, time and time zone that the child can't change, so moving the clock gains no screen time. */
    private fun lockClock() {
        manager.setAutoTimeEnabled(admin, true)
        manager.setAutoTimeZoneEnabled(admin, true)
    }

    /** The child's notices about install approvals, granted so the child can't turn them off. */
    private fun allowNotices() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            manager.setPermissionGrantState(
                admin, packageName, Manifest.permission.POST_NOTIFICATIONS,
                DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED,
            )
        }
    }

    /** A parent opened USB debugging for an hour (internal #549); a debug build never locks it. */
    fun allowDebugging() {
        if (!lockDebugging) {
            return
        }

        manager.clearUserRestriction(admin, UserManager.DISALLOW_DEBUGGING_FEATURES)
        trySetting(Settings.Global.ADB_ENABLED, ADB_ON)
    }

    /** The hour is up: debugging locked, and a live adb session dropped. */
    fun lockDebugging() {
        if (!lockDebugging) {
            return
        }

        manager.addUserRestriction(admin, UserManager.DISALLOW_DEBUGGING_FEATURES)
        manager.setGlobalSetting(admin, Settings.Global.ADB_ENABLED, ADB_OFF)
        trySetting(ADB_WIFI_ENABLED, ADB_OFF)
    }

    /** Whether debugging is open right now, as Android has it. */
    fun debuggingAllowed(): Boolean =
        !manager.getUserRestrictions(admin).getBoolean(UserManager.DISALLOW_DEBUGGING_FEATURES)

    /** Android lets a device owner change only some global settings; the rest throw. */
    private fun trySetting(name: String, value: String) {
        try {
            manager.setGlobalSetting(admin, name, value)
        } catch (e: SecurityException) {
            Log.w(TAG, "the device owner may not set $name", e)
        }
    }

    /**
     * Always-on with lockdown: no internet but through this app's tunnel,
     * except for the apps outside it, which lockdown would otherwise cut off.
     * Without lockdown (an emergency bypass) what the tunnel doesn't route
     * leaves directly.
     */
    fun keepVpnOn(lockdown: Boolean) {
        manager.setAlwaysOnVpnPackage(admin, packageName, lockdown, outside.present())
    }

    /**
     * During an emergency bypass: the phone's Private DNS back to Automatic
     * and locked, so the backup filter the tunnel names is what answers.
     */
    fun lockPrivateDns() {
        manager.addUserRestriction(admin, UserManager.DISALLOW_CONFIG_PRIVATE_DNS)

        if (manager.setGlobalPrivateDnsModeOpportunistic(admin) != DevicePolicyManager.PRIVATE_DNS_SET_NO_ERROR) {
            Log.w(TAG, "Private DNS wasn't set back to Automatic")
        }
    }

    fun unlockPrivateDns() {
        manager.clearUserRestriction(admin, UserManager.DISALLOW_CONFIG_PRIVATE_DNS)
    }

    // Android answers these only for an active admin; after removal it throws instead.
    fun alwaysOn(): Boolean = isOwner() && manager.getAlwaysOnVpnPackage(admin) == packageName

    fun lockdown(): Boolean = alwaysOn() && manager.isAlwaysOnVpnLockdownEnabled(admin)

    fun lockAccounts() {
        manager.addUserRestriction(admin, UserManager.DISALLOW_MODIFY_ACCOUNTS)
    }

    fun allowAccountChanges() {
        manager.clearUserRestriction(admin, UserManager.DISALLOW_MODIFY_ACCOUNTS)
    }

    override fun installCa(ca: CaCertificate): Boolean =
        manager.hasCaCertInstalled(admin, ca.der()) || manager.installCaCert(admin, ca.der())

    fun removeCa(ca: CaCertificate) {
        manager.uninstallCaCert(admin, ca.der())
    }

    /** Lifts every restriction this app set, the VPN lock first so the phone has internet again. */
    fun release() {
        manager.setAlwaysOnVpnPackage(admin, null, false)

        restrictions().forEach { manager.clearUserRestriction(admin, it) }
        manager.clearUserRestriction(admin, UserManager.DISALLOW_MODIFY_ACCOUNTS)
        unlockPrivateDns()

        manager.setUserControlDisabledPackages(admin, emptyList())
        manager.setUninstallBlocked(admin, packageName, false)
    }

    /** The last step of removal: after this the app is an ordinary app. */
    fun stopBeingOwner() {
        manager.clearDeviceOwnerApp(packageName)
    }

    private fun restrictions(): List<String> {
        val always = listOf(
            UserManager.DISALLOW_CONFIG_VPN,
            UserManager.DISALLOW_FACTORY_RESET,
            UserManager.DISALLOW_SAFE_BOOT,
            UserManager.DISALLOW_ADD_USER,
            UserManager.DISALLOW_ADD_MANAGED_PROFILE,
            UserManager.DISALLOW_CONFIG_DATE_TIME,
            // Apps come only from the phone's own stores, where approvals see them;
            // the app's own update is a device-owner install and still goes in.
            UserManager.DISALLOW_INSTALL_UNKNOWN_SOURCES_GLOBALLY,
        )

        val debugging = if (lockDebugging && !debugWindow.open()) {
            listOf(UserManager.DISALLOW_DEBUGGING_FEATURES)
        } else {
            emptyList()
        }

        // App cloning has no public restriction: a known gap (android/README.md).
        val privateSpace = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.VANILLA_ICE_CREAM) {
            listOf(UserManager.DISALLOW_ADD_PRIVATE_PROFILE)
        } else {
            emptyList<String>()
        }

        return always + debugging + privateSpace
    }

    private companion object {
        const val TAG = "OptiGate"
        const val ADB_OFF = "0"
        const val ADB_ON = "1"

        /** Wireless debugging; Settings hides its name from apps. */
        const val ADB_WIFI_ENABLED = "adb_wifi_enabled"
    }
}
