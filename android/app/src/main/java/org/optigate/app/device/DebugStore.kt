package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.DebugWindow

/**
 * The USB debugging window a parent opened (internal #549), kept through
 * restarts so the phone still locks on time with no signal.
 */
class DebugStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** A value that can't be read counts as no window: locked. */
    fun window(): DebugWindow? {
        if (!preferences.contains(END)) {
            return null
        }

        return try {
            DebugWindow(preferences.getLong(BOX_END, 0L), preferences.getLong(END, 0L))
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    fun save(window: DebugWindow?) {
        val editor = preferences.edit()

        if (window == null) {
            editor.clear()
        } else {
            editor.putLong(BOX_END, window.boxEndMs).putLong(END, window.endMs)
        }

        editor.commit()
    }

    private companion object {
        const val FILE = "debugging"
        const val BOX_END = "box_end_ms"
        const val END = "end_ms"
    }
}
