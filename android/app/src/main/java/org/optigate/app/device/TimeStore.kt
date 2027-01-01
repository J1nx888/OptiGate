package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.TimePlan

/** The screen time plan as last received from the box. */
class TimeStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    private val stored = StoredJson(preferences, PLAN) { TimePlan.from(it) }

    /** A copy that can't be read has no version, so the next report fetches it again. */
    fun plan(): TimePlan = stored.read() ?: TimePlan.EMPTY

    /** Until the box sends a copy that can be read, the apps stay as they are (internal #463). */
    fun unreadable(): Boolean = stored.unreadable()

    fun savePlan(plan: TimePlan) = stored.save(plan.toJson())

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "screen_time"
        const val PLAN = "plan"
    }
}
