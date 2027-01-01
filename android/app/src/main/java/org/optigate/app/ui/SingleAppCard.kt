package org.optigate.app.ui

import android.content.Context
import org.optigate.app.R
import org.optigate.app.core.InstalledApp

/**
 * Hand over one app (internal #716): the phone's owner picks an app to pin the
 * phone to before handing it to a younger child. Only on a phone with a
 * screen lock, since the lock is what ends it.
 */
class SingleAppCard(
    private val context: Context,
    private val icons: AppIcons,
    private val start: (InstalledApp) -> Unit,
) {

    fun addTo(column: Column, choices: List<InstalledApp>, screenLocked: Boolean, busy: Boolean) {
        column.card {
            heading(context.getString(R.string.single_app_title))
            caption(context.getString(R.string.single_app_note))

            if (!screenLocked) {
                banner(Tone.WARN, context.getString(R.string.single_app_no_lock))
                return@card
            }

            group(context.getString(R.string.single_app_choose), choices.size, open = false) {
                choices.forEach { app -> appRow(icons.of(app.packageName), app.label, null, if (busy) null else action(app)) }
            }
        }
    }

    private fun action(app: InstalledApp): Column.Action =
        Column.Action(
            context.getString(R.string.single_app_start),
            context.getString(R.string.single_app_start_description, app.label),
        ) { start(app) }
}
