package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences

/**
 * Marks a removal from its first step until its last, kept through a
 * restart, so a removal cut short is finished at the next start
 * (core/RemovalProgress).
 */
class RemovalStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun started(): Boolean = preferences.getBoolean(STARTED, false)

    fun start() {
        preferences.edit().putBoolean(STARTED, true).commit()
    }

    fun done() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "removal"
        const val STARTED = "started"
    }
}
