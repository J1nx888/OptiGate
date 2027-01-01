package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.SafetyCategory

/**
 * Whether a parent has safety scanning on, and the categories a parent
 * doesn't want flagged, as last heard from the box (internal #534), kept through
 * restarts and with no signal. Possible sexual content in a picture is
 * always flagged, whatever the box says.
 */
class SafetyStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun scanning(): Boolean = preferences.getBoolean(SCAN, false)

    fun off(): Set<String> = preferences.getStringSet(OFF, emptySet()).orEmpty() - SafetyCategory.NUDITY

    fun save(scanning: Boolean, off: Set<String>) {
        preferences.edit().putBoolean(SCAN, scanning).putStringSet(OFF, off).commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "safety"
        const val SCAN = "scan"
        const val OFF = "off"
    }
}
