package org.optigate.app.device

import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.content.pm.ResolveInfo
import android.net.Uri
import android.os.Build
import android.provider.AlarmClock
import android.provider.Telephony
import android.telecom.InCallService
import android.telecom.PhoneAccount
import android.telecom.TelecomManager

/**
 * The apps bedtime never pauses: the phone's own dialer, texting app and
 * clock, and this app. Found on the phone each time, so changing the
 * default dialer doesn't lose calls at bedtime. Only a clock that came
 * with the phone counts, so an installed app can't claim to be one.
 */
class AlwaysAllowed(private val context: Context) {

    private val packages = context.packageManager

    private val telecom = context.getSystemService(TelecomManager::class.java)

    fun packages(): Set<String> = calls() + setOfNotNull(Telephony.Sms.getDefaultSmsPackage(context)) + clocks()

    /** What a parent's lock leaves (internal #448): the phone's dialer and this app. */
    fun calls(): Set<String> = setOfNotNull(context.packageName, telecom?.defaultDialerPackage)

    /**
     * What single-app mode leaves besides the pinned app (internal #716): the
     * dialer and this app, and the system apps a call needs on the way:
     * the one that places a dialled call and the screen that shows it.
     */
    fun whilePinned(): Set<String> = calls() + callPlacers() + inCallScreens()

    /**
     * The phone's own call placers: system apps that take the number the
     * dialer hands on and place the call, such as Android's Telecom, a
     * package apart from the dialer. Without them a dialled call never
     * goes out while the phone is pinned.
     */
    private fun callPlacers(): Set<String> =
        PLACING.flatMap { handlers(Intent(it, Uri.fromParts(PhoneAccount.SCHEME_TEL, "", null))) }
            .map { it.activityInfo.applicationInfo }
            .filter { it.flags and ApplicationInfo.FLAG_SYSTEM != 0 }
            .map { it.packageName }
            .toSet()

    /**
     * The phone's own in-call screens: system apps whose InCallService
     * shows the call, such as Samsung's, which is a package apart from its
     * dialer, so a call can be seen and answered while pinned.
     */
    private fun inCallScreens(): Set<String> =
        services(Intent(InCallService.SERVICE_INTERFACE))
            .map { it.serviceInfo }
            .filter { it.applicationInfo.flags and ApplicationInfo.FLAG_SYSTEM != 0 }
            .filter { it.metaData?.getBoolean(TelecomManager.METADATA_IN_CALL_SERVICE_UI, false) == true }
            .map { it.packageName }
            .toSet()

    private fun clocks(): Set<String> =
        handlers(Intent(AlarmClock.ACTION_SHOW_ALARMS))
            .map { it.activityInfo.applicationInfo }
            .filter { it.flags and ApplicationInfo.FLAG_SYSTEM != 0 }
            .map { it.packageName }
            .toSet()

    private fun handlers(intent: Intent): List<ResolveInfo> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packages.queryIntentActivities(intent, PackageManager.ResolveInfoFlags.of(DEFAULT_ONLY.toLong()))
        } else {
            @Suppress("DEPRECATION")
            packages.queryIntentActivities(intent, DEFAULT_ONLY)
        }

    private fun services(intent: Intent): List<ResolveInfo> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packages.queryIntentServices(intent, PackageManager.ResolveInfoFlags.of(WITH_META_DATA.toLong()))
        } else {
            @Suppress("DEPRECATION")
            packages.queryIntentServices(intent, WITH_META_DATA)
        }

    private companion object {
        const val DEFAULT_ONLY = PackageManager.MATCH_DEFAULT_ONLY
        const val WITH_META_DATA = PackageManager.GET_META_DATA

        // A dialled call, and the dialer's own for any number, emergency ones too (hidden in the SDK).
        val PLACING = listOf(Intent.ACTION_CALL, "android.intent.action.CALL_PRIVILEGED")
    }
}
