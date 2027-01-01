package org.optigate.app.device

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build

/**
 * Takes away, at removal, the location, media and text permissions the
 * device owner granted the app. Android ends the app's process the moment one of
 * them is revoked, and giving up device owner only unlocks them, so from
 * Android 13 the app revokes them itself once it is no longer device owner,
 * and Android does it when the process ends. Older Android has no such
 * call: they are denied as the last step while still device owner, with
 * the report alarm set first, so a start soon after finishes the removal.
 */
class GrantRelease(
    private val context: Context,
    private val location: LocationControl,
    private val media: MediaAccess,
    private val texts: TextAccess,
    private val wake: ReportAlarm,
) {

    /** Before Android 13 this may end the process. */
    fun whileOwner() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            wake.next()
            location.deny()
            media.deny()
            texts.deny()
        }
    }

    /** One call per kind: Android drops a whole call it can't place. */
    fun afterOwner() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            for (kind in listOf(location.permissions(), media.permissions(), texts.permissions())) {
                val held = kind.filter { granted(it) }

                if (held.isNotEmpty()) {
                    context.revokeSelfPermissionsOnKill(held)
                }
            }
        }
    }

    private fun granted(permission: String): Boolean =
        context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
}
