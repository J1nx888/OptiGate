package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONException
import org.json.JSONObject
import org.optigate.app.core.SingleApp

/** The newest time in single-app mode (internal #716), on or ended, kept through restarts. */
class SingleAppStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** One that can't be read counts as none; the pin itself is Android's, which LockTask releases. */
    fun last(): SingleApp? {
        val text = preferences.getString(LAST, null) ?: return null

        return try {
            SingleApp.from(JSONObject(text))
        } catch (e: JSONException) {
            null
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    fun save(singleApp: SingleApp) {
        preferences.edit().putString(LAST, singleApp.toJson().toString()).commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "single_app"
        const val LAST = "last"
    }
}
