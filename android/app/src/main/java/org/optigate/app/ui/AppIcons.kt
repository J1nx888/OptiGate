package org.optigate.app.ui

import android.content.Context
import android.content.pm.PackageManager
import android.graphics.drawable.Drawable

/** Each app's own icon, as the phone's launcher shows it; none for an app no longer installed. */
class AppIcons(context: Context) {

    private val packages = context.packageManager

    fun of(packageName: String): Drawable? =
        try {
            packages.getApplicationIcon(packageName)
        } catch (e: PackageManager.NameNotFoundException) {
            null
        }
}
