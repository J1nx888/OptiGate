package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.Hold

/** A parent's pause or lock as last heard from the box, kept through restarts and with no signal. */
class HoldStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** A value that can't be read is kept as a lock: a parent asked for something, so this fails closed. */
    fun hold(): Hold? {
        val key = preferences.getString(HOLD, null) ?: return null

        return try {
            Hold.from(key)
        } catch (e: IllegalArgumentException) {
            Hold.LOCK
        }
    }

    /** The box's name for it: when it began, as the policy said. */
    fun since(): String? = preferences.getString(SINCE, null)

    fun save(hold: Hold?, since: String?) {
        preferences.edit().putString(HOLD, hold?.key).putString(SINCE, since).commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "hold"
        const val HOLD = "hold"
        const val SINCE = "hold_since"
    }
}
