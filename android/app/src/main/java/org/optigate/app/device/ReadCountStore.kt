package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.ReadCounts
import org.optigate.app.core.Said

/**
 * The reads of texts and searches counted since scanning was turned on
 * (internal #535, design note 11.3). `context` is device-protected storage, so a
 * check-in before the first unlock still reports them.
 */
class ReadCountStore(context: Context, private val clock: () -> Long) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** Words handed to the judge, counted for their readers. */
    @Synchronized
    fun heard(said: List<Said>) {
        if (said.isEmpty()) {
            return
        }

        val counted = counts().heard(said, clock())

        preferences.edit().putString(COUNTS, counted.toJson().toString()).commit()
    }

    /** The box took a conversation to judge (internal #535 step 7). */
    @Synchronized
    fun windowSent() {
        preferences.edit().putString(COUNTS, counts().windowSent(clock()).toJson().toString()).commit()
    }

    @Synchronized
    fun counts(): ReadCounts = ReadCounts.fromText(preferences.getString(COUNTS, null))

    /** Scanning was turned on or off, or management removed: counting starts again from 0. */
    @Synchronized
    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "safety_reads"
        const val COUNTS = "counts"
    }
}
