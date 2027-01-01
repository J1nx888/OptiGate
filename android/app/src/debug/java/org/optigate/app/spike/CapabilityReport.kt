package org.optigate.app.spike

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import android.app.AppOpsManager
import android.app.NotificationManager
import android.app.admin.DevicePolicyManager
import android.app.role.RoleManager
import android.app.usage.UsageStatsManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.os.Process
import android.os.UserManager
import android.provider.MediaStore
import android.view.accessibility.AccessibilityManager
import org.json.JSONObject

/**
 * Everything the spike needs to know about the phone in one report
 * (design note 12.2 #1): the build, device-owner state, each permission's
 * grant state and real access, special accesses, standby bucket, the
 * media index, restrictions, and Android's content-safety API.
 */
class CapabilityReport(private val context: Context) {

    private val policy = context.getSystemService(DevicePolicyManager::class.java)

    private val users = context.getSystemService(UserManager::class.java)

    fun collect(): JSONObject =
        JSONObject()
            .put("build", build())
            .put("deviceOwner", policy.isDeviceOwnerApp(context.packageName))
            .put("permissions", permissions())
            .put("special", special())
            .put("standbyBucket", context.getSystemService(UsageStatsManager::class.java).appStandbyBucket)
            .put("ignoringBatteryOptimizations", context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName))
            .put("media", media())
            .put("restrictions", restrictions())
            .put("contentSafety", ContentSafetyProbe(context.getSystemService(RoleManager::class.java)).describe())
            .put("sms", SmsProbe(context.contentResolver).counts())

    private fun build(): JSONObject =
        JSONObject()
            .put("sdk", Build.VERSION.SDK_INT)
            .put("release", Build.VERSION.RELEASE)
            .put("model", Build.MODEL)
            .put("fingerprint", Build.FINGERPRINT)

    private fun permissions(): JSONObject {
        val states = SpikeGrants(context).states()

        val result = JSONObject()

        states.forEach { (permission, state) ->
            result.put(permission, JSONObject().put("policyState", state ?: JSONObject.NULL).put("granted", granted(permission)))
        }

        listOf(Manifest.permission.WRITE_SECURE_SETTINGS, Manifest.permission.PACKAGE_USAGE_STATS).forEach {
            result.put(it, JSONObject().put("granted", granted(it)))
        }

        return result
    }

    private fun special(): JSONObject =
        JSONObject()
            .put("allFilesAccess", Environment.isExternalStorageManager())
            .put("notificationListener", context.getSystemService(NotificationManager::class.java).isNotificationListenerAccessGranted(ComponentName(context, SpikeNotificationListener::class.java)))
            .put("accessibility", accessibilityOn())
            .put("restrictedSettings", restrictedSettings())

    private fun accessibilityOn(): Boolean =
        context.getSystemService(AccessibilityManager::class.java)
            .getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
            .any { it.resolveInfo.serviceInfo.packageName == context.packageName }

    /** The app-op behind Android 13+ "Allow restricted settings"; not in the public SDK. Android 17 refuses to say. */
    private fun restrictedSettings(): String =
        try {
            val mode = context.getSystemService(AppOpsManager::class.java)
                .unsafeCheckOpNoThrow(RESTRICTED_SETTINGS_OP, Process.myUid(), context.packageName)

            if (mode == AppOpsManager.MODE_ALLOWED) "allowed" else "mode $mode"
        } catch (unknown: IllegalArgumentException) {
            "unknown op"
        } catch (refused: SecurityException) {
            "refused: needs MANAGE_APPOPS"
        }

    private fun media(): JSONObject {
        val catalog = MediaCatalog(context)

        return JSONObject().put("version", catalog.version()).put("generation", catalog.generation())
    }

    private fun restrictions(): JSONObject {
        val result = JSONObject()

        RESTRICTIONS.forEach { result.put(it, users.hasUserRestriction(it)) }

        return result
    }

    private fun granted(permission: String): Boolean =
        context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private companion object {
        const val RESTRICTED_SETTINGS_OP = "android:access_restricted_settings"

        val RESTRICTIONS = listOf(
            UserManager.DISALLOW_ADD_MANAGED_PROFILE,
            UserManager.DISALLOW_ADD_USER,
            UserManager.DISALLOW_DEBUGGING_FEATURES,
            UserManager.DISALLOW_INSTALL_UNKNOWN_SOURCES,
        )
    }
}
