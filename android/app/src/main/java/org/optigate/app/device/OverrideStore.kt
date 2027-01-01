package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONException
import org.optigate.app.core.Overrides

/** The parent's actions on the phone (Overrides), kept through restarts and with no signal. */
class OverrideStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** What can't be read is dropped: the box's own policy then applies, as it would without that action. */
    fun overrides(): Overrides {
        val text = preferences.getString(OVERRIDES, null) ?: return Overrides.NONE

        return try {
            Overrides.from(JSONArray(text))
        } catch (e: JSONException) {
            Overrides.NONE
        }
    }

    fun save(overrides: Overrides) {
        val written = preferences.edit()
            .putString(OVERRIDES, overrides.toJson().toString())
            .commit()
        check(written) { "the parent's change wasn't saved" }
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "overrides"
        const val OVERRIDES = "overrides"
    }
}
