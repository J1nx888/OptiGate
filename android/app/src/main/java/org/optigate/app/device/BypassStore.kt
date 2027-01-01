package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONException
import org.optigate.app.core.BypassHistory

/** The phone's log of emergency bypasses, kept through restarts and with no signal. */
class BypassStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** A log that can't be read counts as empty: no bypass, so protection stays on. */
    fun history(): BypassHistory {
        val text = preferences.getString(HISTORY, null) ?: return BypassHistory.EMPTY

        return try {
            BypassHistory.from(JSONArray(text))
        } catch (e: JSONException) {
            BypassHistory.EMPTY
        } catch (e: IllegalArgumentException) {
            BypassHistory.EMPTY
        }
    }

    fun save(history: BypassHistory) {
        preferences.edit().putString(HISTORY, history.toJson().toString()).commit()
    }

    private companion object {
        const val FILE = "bypass"
        const val HISTORY = "history"
    }
}
