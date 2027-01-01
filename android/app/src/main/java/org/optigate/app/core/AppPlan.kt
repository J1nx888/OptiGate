package org.optigate.app.core

import org.optigate.app.core.ApprovalList.Decision

/**
 * What the phone must change so its apps match the child's approvals
 * (the internal design notes, "Install approvals"). `paused`
 * and `hidden` are the apps this app paused or hid before; nothing else
 * is ever unpaused or unhidden. `approved` is the part of `unpause` a
 * parent approved, which the child is told of; `waiting` the part of
 * `pause` now waiting for a parent.
 *
 * An app a parent turned down stays paused until it is gone (internal #463):
 * Android can refuse the uninstall, for one an active device admin.
 */
class AppPlan private constructor(
    val pause: Set<String>,
    val waiting: Set<String>,
    val unpause: Set<String>,
    val hide: Set<String>,
    val unhide: Set<String>,
    val uninstall: Set<String>,
    val approved: Set<String>,
) {

    fun isEmpty(): Boolean =
        pause.isEmpty() && unpause.isEmpty() && hide.isEmpty() && unhide.isEmpty() && uninstall.isEmpty()

    companion object {

        /** `list` null means the phone hasn't heard from the box yet: nothing is held back. */
        fun of(list: ApprovalList?, apps: List<InstalledApp>, paused: Set<String>, hidden: Set<String>): AppPlan {
            if (list == null || !list.on) {
                return AppPlan(emptySet(), emptySet(), paused, emptySet(), hidden, emptySet(), emptySet())
            }

            // Android refuses to pause these, and the box never lets a parent turn them down.
            val held = apps.filter { it.pausable }
            val turnedDown = held.filter { list.decision(it.packageName) == Decision.NOT_APPROVED }
            val waiting = held.filter { list.decision(it.packageName) == Decision.WAITING }.map { it.packageName }.toSet()

            val hide = turnedDown.filter { it.preloaded }.map { it.packageName }.toSet()
            val uninstall = turnedDown.filterNot { it.preloaded }.map { it.packageName }.toSet()
            val keepPaused = waiting + hide + uninstall
            val unpause = paused - keepPaused

            return AppPlan(
                pause = keepPaused - paused,
                waiting = waiting - paused,
                unpause = unpause,
                hide = hide - hidden,
                unhide = hidden - hide,
                uninstall = uninstall,
                approved = unpause.filter { list.decision(it) == Decision.APPROVED }.toSet(),
            )
        }
    }
}
