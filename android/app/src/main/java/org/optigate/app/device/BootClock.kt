package org.optigate.app.device

import android.content.ContentResolver
import android.os.SystemClock
import android.provider.Settings

/** Time since boot and which boot this is: clocks a child can't set. */
class BootClock(private val resolver: ContentResolver) {

    fun sinceBootMs(): Long = SystemClock.elapsedRealtime()

    fun boot(): Int = Settings.Global.getInt(resolver, Settings.Global.BOOT_COUNT, UNKNOWN_BOOT)

    private companion object {
        const val UNKNOWN_BOOT = 0
    }
}
