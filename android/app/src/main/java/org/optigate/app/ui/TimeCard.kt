package org.optigate.app.ui

import android.content.Context
import org.optigate.app.R
import org.optigate.app.core.TimeRequest
import org.optigate.app.core.TimeToday

/**
 * Today's time (internal #481): what's left of the whole phone's limit and of
 * each app's, any limit a parent turned off for today, the answer to the
 * last request, and Ask for more time, which used to live only on the
 * notices.
 */
class TimeCard(
    private val context: Context,
    private val icons: AppIcons,
    private val ask: (packageName: String?) -> Unit,
) {

    fun addTo(column: Column, time: TimeToday, asking: Boolean) {
        if (!time.limited) {
            return
        }

        column.card {
            heading(context.getString(R.string.time_title))

            if (!time.counting) {
                banner(Tone.WARN, context.getString(R.string.limit_no_access_text))
            }

            time.phone?.let { phone(this, it, asking) }
            time.apps.forEach { app(this, it, asking) }
        }
    }

    private fun phone(column: Column, limit: TimeToday.Limit, asking: Boolean) {
        column.banner(
            when {
                limit.unlimited -> Tone.GOOD
                limit.up -> Tone.BAD
                else -> Tone.INFO
            },
            left(limit),
        )
        answer(limit)?.let { column.caption(it) }

        if (askable(limit)) {
            column.button(context.getString(R.string.limit_ask), ButtonStyle.TONAL, enabled = !asking) { ask(null) }
        }
    }

    private fun app(column: Column, limit: TimeToday.Limit, asking: Boolean) {
        val name = limit.label ?: limit.packageName.orEmpty()
        val note = listOfNotNull(left(limit), answer(limit)).joinToString(NOTE_SEPARATOR)
        val action = if (askable(limit) && !asking) {
            Column.Action(
                context.getString(R.string.time_ask),
                context.getString(R.string.time_ask_description, name),
            ) { ask(limit.packageName) }
        } else {
            null
        }

        column.appRow(limit.packageName?.let { icons.of(it) }, name, note, action)
    }

    /** Asking is offered once the time is up or nearly up, like the notices. */
    private fun askable(limit: TimeToday.Limit): Boolean = limit.canAsk && limit.leftMinutes <= ASK_FROM_MINUTES

    private fun left(limit: TimeToday.Limit): String =
        when {
            limit.unlimited -> context.getString(R.string.time_unlimited)
            limit.up -> context.getString(R.string.time_up)
            else -> context.resources.getQuantityString(
                R.plurals.time_left, limit.leftMinutes.toInt(), limit.leftMinutes.toInt(),
            )
        }

    private fun answer(limit: TimeToday.Limit): String? =
        when (limit.request?.status) {
            TimeRequest.Status.WAITING -> context.getString(R.string.limit_waiting)
            TimeRequest.Status.DECLINED -> context.getString(R.string.limit_declined)
            TimeRequest.Status.GRANTED, null -> null
        }

    private companion object {
        const val NOTE_SEPARATOR = " · "
        const val ASK_FROM_MINUTES = 15L
    }
}
