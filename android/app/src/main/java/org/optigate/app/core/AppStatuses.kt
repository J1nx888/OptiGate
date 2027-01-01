package org.optigate.app.core

import org.optigate.app.core.ApprovalList.Decision

/**
 * The child's apps by approval, for the app's screen (internal #455): approved
 * ones they can use, ones waiting for a parent, and ones a parent didn't
 * approve, so they know why an app is paused or gone. Apps Android won't
 * pause are always allowed and left out. Labels are sorted for reading.
 */
class AppStatuses private constructor(
    val on: Boolean,
    val approved: List<Entry>,
    val waiting: List<Entry>,
    val notApproved: List<Entry>,
) {

    /** One app as the child sees it: its package (for its icon) and its name. */
    class Entry(val packageName: String, val label: String)

    companion object {

        /** `list` null means the box hasn't answered yet, which reads as off. */
        fun of(list: ApprovalList?, apps: List<InstalledApp>): AppStatuses {
            if (list == null || !list.on) {
                return AppStatuses(false, emptyList(), emptyList(), emptyList())
            }

            val decisions: ApprovalList = list
            val held = apps.filter { it.pausable }

            fun labelled(decision: Decision): List<Entry> =
                held.filter { decisions.decision(it.packageName) == decision }
                    .map { Entry(it.packageName, it.label) }
                    .sortedBy { it.label.lowercase() }

            // An uninstalled app isn't on the phone to name, so the list's package name stands in.
            val gone = decisions.notApproved().filter { pkg -> held.none { it.packageName == pkg } }

            return AppStatuses(
                on = true,
                approved = labelled(Decision.APPROVED),
                waiting = labelled(Decision.WAITING),
                notApproved = labelled(Decision.NOT_APPROVED) + gone.sorted().map { Entry(it, it) },
            )
        }
    }
}
