package org.optigate.app.ui

import android.content.Context
import android.text.format.DateUtils
import org.optigate.app.R
import org.optigate.app.core.Hold
import org.optigate.app.core.TimeToday
import org.optigate.app.device.RightNow

/**
 * "Right now" in Parent options: what a parent can change on the phone
 * itself, with no signal needed (it reaches the box at the next report):
 * add time for today, end a pause or lock or single-app mode, turn
 * bedtime or downtime off for a while.
 */
class ParentControls(private val context: Context, private val actions: Actions) {

    /** What the screen does when a parent picks one. */
    interface Actions {
        fun addTime(packageName: String?, minutes: Int)
        fun endHold()
        fun endSingleApp()
        fun screenTimeOff(untilMs: Long)
    }

    fun addTo(column: Column, now: RightNow, busy: Boolean, nowMs: Long) {
        column.heading(context.getString(R.string.right_now_title))
        column.caption(context.getString(R.string.right_now_note))

        hold(column, now.hold, busy)
        singleApp(column, now.singleApp, busy)
        screenTime(column, now, busy, nowMs)
        time(column, now.time, busy)
    }

    private fun hold(column: Column, hold: Hold?, busy: Boolean) {
        hold ?: return

        val locked = hold == Hold.LOCK
        column.banner(Tone.WARN, context.getString(if (locked) R.string.right_now_locked else R.string.right_now_paused))
        column.button(
            context.getString(if (locked) R.string.right_now_unlock else R.string.right_now_end_pause),
            ButtonStyle.TONAL,
            enabled = !busy,
        ) { actions.endHold() }
    }

    /** Single-app mode (internal #716): the way out if the phone's owner can't end it. */
    private fun singleApp(column: Column, packageName: String?, busy: Boolean) {
        packageName ?: return

        column.banner(Tone.WARN, context.getString(R.string.right_now_single_app))
        column.button(context.getString(R.string.right_now_end_single_app), ButtonStyle.TONAL, enabled = !busy) {
            actions.endSingleApp()
        }
    }

    private fun screenTime(column: Column, now: RightNow, busy: Boolean, nowMs: Long) {
        now.screenTimeOffUntilMs?.let {
            column.caption(context.getString(R.string.right_now_screen_time_off, time(it)))
            return
        }

        val period = now.period ?: return
        val heading = if (period.bedtime) R.string.right_now_bedtime else R.string.right_now_downtime

        column.text(context.getString(heading, time(period.endMs)))
        column.buttonRow(
            listOf(
                offFor(R.string.right_now_off_30, minOf(nowMs + HALF_HOUR_MS, period.endMs)),
                offFor(R.string.right_now_off_60, minOf(nowMs + HOUR_MS, period.endMs)),
                offFor(R.string.right_now_off_rest, period.endMs),
            ),
            enabled = !busy,
        )
    }

    private fun offFor(label: Int, untilMs: Long): Column.Action {
        val text = context.getString(label)
        return Column.Action(text, context.getString(R.string.right_now_off_description, text)) {
            actions.screenTimeOff(untilMs)
        }
    }

    private fun time(column: Column, time: TimeToday, busy: Boolean) {
        if (!time.limited) {
            return
        }

        column.text(context.getString(R.string.right_now_add_title))
        time.phone?.let { target(column, null, context.getString(R.string.right_now_whole_phone), it, busy) }
        time.apps.forEach { target(column, it.packageName, it.label ?: it.packageName.orEmpty(), it, busy) }
    }

    private fun target(column: Column, packageName: String?, name: String, limit: TimeToday.Limit, busy: Boolean) {
        column.caption(name)

        if (limit.unlimited) {
            column.caption(context.getString(R.string.time_unlimited))
            return
        }

        column.buttonRow(
            AMOUNTS.map { (label, minutes) ->
                val text = context.getString(label)
                Column.Action(text, context.getString(R.string.right_now_add_description, text, name)) {
                    actions.addTime(packageName, minutes)
                }
            },
            enabled = !busy,
        )
    }

    private fun time(ms: Long): String = DateUtils.formatDateTime(context, ms, DateUtils.FORMAT_SHOW_TIME)

    private companion object {
        const val HALF_HOUR_MS = 30L * 60L * 1000L
        const val HOUR_MS = 60L * 60L * 1000L

        val AMOUNTS = listOf(
            R.string.right_now_add_15 to 15,
            R.string.right_now_add_60 to 60,
            R.string.right_now_add_unlimited to TimeToday.UNLIMITED_MINUTES,
        )
    }
}
