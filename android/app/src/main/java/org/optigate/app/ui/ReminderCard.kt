package org.optigate.app.ui

import android.content.Context
import org.optigate.app.R
import org.optigate.app.core.ReminderLead
import org.optigate.app.core.Reminders

/** Reminders (internal #717): the child turns each of the 15, 5 and 1 minute reminders on or off. */
class ReminderCard(private val context: Context, private val actions: Actions) {

    /** What the screen does with the child's taps. */
    interface Actions {
        fun remind(lead: ReminderLead, on: Boolean)
        fun openSettings()
    }

    /** `silenced`: the phone's settings keep the reminders from showing or making a sound. */
    fun addTo(column: Column, reminders: Reminders, silenced: Boolean) {
        column.card {
            heading(context.getString(R.string.reminder_title))
            caption(context.getString(R.string.reminder_note))

            if (silenced) {
                banner(Tone.WARN, context.getString(R.string.reminder_silenced))
                button(context.getString(R.string.reminder_settings), ButtonStyle.TONAL) { actions.openSettings() }
            }

            ReminderLead.values().forEach { lead ->
                val label = context.resources.getQuantityString(R.plurals.reminder_lead, lead.minutes, lead.minutes)
                switch(label, reminders.wants(lead)) { on -> actions.remind(lead, on) }
            }
        }
    }
}
