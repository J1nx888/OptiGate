package org.optigate.app.ui

import android.content.Context
import org.optigate.app.R
import org.optigate.app.core.AppStatuses

/**
 * Your apps (internal #455, redesigned in #481): the apps waiting for a parent,
 * the ones not approved and the approved ones, each a group with the
 * apps' own icons. Waiting is open, since that's what the child checks;
 * the long approved list starts closed.
 */
class AppsCard(
    private val context: Context,
    private val icons: AppIcons,
    private val openStore: (packageName: String) -> Unit,
) {

    fun addTo(column: Column, apps: AppStatuses) {
        if (!apps.on) {
            return
        }

        column.card {
            heading(context.getString(R.string.apps_title))

            if (apps.waiting.isEmpty() && apps.notApproved.isEmpty() && apps.approved.isEmpty()) {
                caption(context.getString(R.string.apps_none))
            }

            group(this, R.string.apps_waiting, R.string.apps_waiting_note, apps.waiting, open = true, store = true)
            group(this, R.string.apps_not_approved, R.string.apps_not_approved_note, apps.notApproved, open = false, store = true)
            group(this, R.string.apps_approved, null, apps.approved, open = false, store = false)
        }
    }

    /** `store` adds a Play Store link to each row, to see what an app is before a parent decides. */
    private fun group(
        column: Column,
        heading: Int,
        note: Int?,
        entries: List<AppStatuses.Entry>,
        open: Boolean,
        store: Boolean,
    ) {
        if (entries.isEmpty()) {
            return
        }

        val noteText = note?.let { context.getString(it) }
        column.group(context.getString(heading), entries.size, open) {
            entries.forEach { appRow(icons.of(it.packageName), it.label, noteText, if (store) storeLink(it) else null) }
        }
    }

    private fun storeLink(entry: AppStatuses.Entry): Column.Action =
        Column.Action(
            context.getString(R.string.apps_store),
            context.getString(R.string.apps_store_description, entry.label),
        ) { openStore(entry.packageName) }
}
