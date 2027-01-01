package org.optigate.app.device

import android.content.SharedPreferences
import org.json.JSONException
import org.json.JSONObject

/**
 * One value from the box kept as JSON in preferences, telling one never
 * received from one that can't be read (internal #463): what an unreadable copy
 * governs stays as it is until the box sends one that can be, rather than
 * reading as "nothing paused".
 */
class StoredJson<T : Any>(
    private val preferences: SharedPreferences,
    private val key: String,
    private val parse: (JSONObject) -> T,
) {

    /** Null when there is none, or it can't be read. */
    fun read(): T? {
        val text = preferences.getString(key, null) ?: return null

        return try {
            parse(JSONObject(text))
        } catch (e: JSONException) {
            null
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    /** There is a copy, but it can't be read. */
    fun unreadable(): Boolean = preferences.contains(key) && read() == null

    fun save(json: JSONObject) {
        preferences.edit().putString(key, json.toString()).commit()
    }
}
