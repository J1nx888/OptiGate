package org.optigate.app.ui

import android.content.Context
import android.text.format.DateUtils
import org.optigate.app.R
import org.optigate.app.core.Bypass
import org.optigate.app.core.UnlockCode

/**
 * "Emergency: OptiGate is down" in Parent options: a parent turns
 * OptiGate's filtering off until the box is back or for a few hours, with
 * a backup filter on, or turns it back on; and the phone's own log of the
 * last few times.
 */
class BypassCard(private val context: Context, private val actions: Actions) {

    /** What the screen does when a parent picks one; `forMs` null is until OptiGate is back. */
    interface Actions {
        fun start(forMs: Long?, choice: CharSequence)
        fun end()
    }

    fun addTo(column: Column, current: Bypass?, recent: List<Bypass>, busy: Boolean) {
        column.heading(context.getString(R.string.bypass_title))

        if (current == null) {
            column.caption(context.getString(R.string.bypass_note))
            column.buttonRow(listOf(choice(R.string.bypass_until_back, null)), !busy)
            column.buttonRow(HOURS.map { (label, hours) -> choice(label, hours * HOUR_MS) }, !busy)
        } else {
            column.banner(Tone.WARN, status(current))
            column.button(context.getString(R.string.bypass_end), ButtonStyle.TONAL, enabled = !busy) { actions.end() }
        }

        val past = recent.filterNot { it.active() }

        if (past.isNotEmpty()) {
            column.caption(context.getString(R.string.bypass_past))
            past.forEach { column.caption(line(it)) }
        }
    }

    /** What the phone's status card says while one is on. */
    fun status(bypass: Bypass): String {
        val untilMs = bypass.untilMs

        return if (untilMs == null) {
            context.getString(R.string.bypass_on_until_back)
        } else {
            context.getString(R.string.bypass_on_until, time(untilMs))
        }
    }

    private fun choice(label: Int, forMs: Long?): Column.Action {
        val text = context.getString(label)

        return Column.Action(text, context.getString(R.string.bypass_choice_description, text)) {
            actions.start(forMs, text)
        }
    }

    private fun line(bypass: Bypass): String {
        val code = context.getString(
            if (bypass.code == UnlockCode.PARENT_CODE) R.string.bypass_code_parent else R.string.bypass_code_recovery,
        )
        val ending = context.getString(
            when (bypass.ending) {
                Bypass.Ending.BOX_BACK -> R.string.bypass_ended_box_back
                Bypass.Ending.TIME_UP -> R.string.bypass_ended_time_up
                Bypass.Ending.ON_PHONE -> R.string.bypass_ended_on_phone
                Bypass.Ending.FROM_DASHBOARD -> R.string.bypass_ended_dashboard
                Bypass.Ending.REMOVED, null -> R.string.bypass_ended_removed
            },
        )

        return context.getString(
            R.string.bypass_past_line, moment(bypass.startMs), moment(bypass.endMs ?: bypass.startMs), code, ending,
        )
    }

    private fun time(ms: Long): String = DateUtils.formatDateTime(context, ms, DateUtils.FORMAT_SHOW_TIME)

    private fun moment(ms: Long): String =
        DateUtils.formatDateTime(context, ms, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME)

    private companion object {
        const val HOUR_MS = 60L * 60L * 1000L

        /** Owner's choice (2026-12-10): a few hours, never open-ended unless until OptiGate is back. */
        val HOURS = listOf(
            R.string.bypass_1_hour to 1L,
            R.string.bypass_4_hours to 4L,
            R.string.bypass_12_hours to 12L,
        )
    }
}
