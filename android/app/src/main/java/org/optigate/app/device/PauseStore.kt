package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences

/** The apps each reason holds paused, and the apps Android won't pause (as UnpausableApps keeps them). */
class PauseStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun held(reason: PauseLedger.Reason): Set<String> = set(reason.key)

    fun saveHeld(reason: PauseLedger.Reason, packages: Set<String>) = saveSet(reason.key, packages)

    fun unpausable(): Set<String> = set(UNPAUSABLE)

    fun saveUnpausable(packages: Set<String>) = saveSet(UNPAUSABLE, packages)

    fun clear() {
        preferences.edit().clear().commit()
    }

    /** A copy, since SharedPreferences hands out its own set. */
    private fun set(key: String): Set<String> = preferences.getStringSet(key, emptySet()).orEmpty().toSet()

    private fun saveSet(key: String, packages: Set<String>) {
        preferences.edit().putStringSet(key, packages).commit()
    }

    private companion object {
        const val FILE = "pauses"
        const val UNPAUSABLE = "unpausable"
    }
}
