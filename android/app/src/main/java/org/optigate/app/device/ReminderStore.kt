package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.ReminderLead
import org.optigate.app.core.Reminders
import org.optigate.app.core.RemindersTold

/** The child's reminder choices, kept only on the phone, and the last bedtime or downtime reminder given (internal #717). */
class ReminderStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun reminders(): Reminders {
        val off = preferences.getStringSet(OFF, emptySet()).orEmpty()

        return Reminders(ReminderLead.values().filter { it.name in off }.toSet())
    }

    fun save(reminders: Reminders) {
        val off = ReminderLead.values().filterNot { reminders.wants(it) }.map { it.name }.toSet()

        preferences.edit().putStringSet(OFF, off).commit()
    }

    fun told(): RemindersTold = RemindersTold.from(preferences.getStringSet(TOLD, emptySet()).orEmpty())

    fun saveTold(told: RemindersTold) {
        preferences.edit().putStringSet(TOLD, told.toSet()).commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "reminders"
        const val OFF = "off"
        const val TOLD = "told"
    }
}
