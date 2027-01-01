package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.LocationFix
import org.optigate.app.core.LocationPlan

/**
 * Location sharing as last heard from the box, kept through restarts and
 * with no signal, the last position the location service found, and the
 * Locate now asked for and answered (internal #532). The position goes when
 * sharing stops.
 */
class LocationStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun plan(): LocationPlan {
        val share = preferences.getBoolean(SHARE, false)

        return LocationPlan(share, share && preferences.getBoolean(LOCK, false))
    }

    fun savePlan(plan: LocationPlan) {
        val editor = preferences.edit()
            .putBoolean(SHARE, plan.share)
            .putBoolean(LOCK, plan.lock)

        if (!plan.share) {
            editor.remove(LATITUDE).remove(LONGITUDE).remove(ACCURACY).remove(FIXED).remove(PROVIDER)
        }

        editor.commit()
    }

    /** A value that can't be read counts as no position yet. */
    fun fix(): LocationFix? {
        val provider = preferences.getString(PROVIDER, null) ?: return null

        return try {
            LocationFix(
                preferences.getLong(LATITUDE, 0L),
                preferences.getLong(LONGITUDE, 0L),
                preferences.getInt(ACCURACY, 0),
                preferences.getLong(FIXED, 0L),
                provider,
            )
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    fun saveFix(fix: LocationFix) {
        preferences.edit()
            .putLong(LATITUDE, fix.latitudeE7)
            .putLong(LONGITUDE, fix.longitudeE7)
            .putInt(ACCURACY, fix.accuracyM)
            .putLong(FIXED, fix.fixedMs)
            .putString(PROVIDER, fix.provider)
            .commit()
    }

    /** The Locate now the box is waiting on, or none. */
    fun wanted(): Long? = preferences.getLong(WANTED, NONE).takeIf { it != NONE }

    fun saveWanted(requestMs: Long?) {
        preferences.edit().putLong(WANTED, requestMs ?: NONE).commit()
    }

    /** The last Locate now a fresh position was looked for. */
    fun answered(): Long? = preferences.getLong(ANSWERED, NONE).takeIf { it != NONE }

    fun saveAnswered(requestMs: Long) {
        preferences.edit().putLong(ANSWERED, requestMs).commit()
    }

    /** When a GPS position was last looked for, or 0. */
    fun gpsTriedMs(): Long = preferences.getLong(GPS_TRIED, NONE)

    fun saveGpsTried(nowMs: Long) {
        preferences.edit().putLong(GPS_TRIED, nowMs).commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "location"
        const val SHARE = "share"
        const val LOCK = "lock"
        const val LATITUDE = "latitude_e7"
        const val LONGITUDE = "longitude_e7"
        const val ACCURACY = "accuracy_m"
        const val FIXED = "fixed_ms"
        const val PROVIDER = "provider"
        const val WANTED = "locate_wanted"
        const val ANSWERED = "locate_answered"
        const val GPS_TRIED = "gps_tried_ms"
        const val NONE = 0L
    }
}
