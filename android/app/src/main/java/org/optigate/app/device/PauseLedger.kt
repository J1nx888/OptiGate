package org.optigate.app.device

import org.optigate.app.core.UnpausableApps

/**
 * Pausing apps, shared by install approvals, screen time, daily limits and
 * a parent's pause or lock (the internal design notes, "Pausing
 * is shared"): each reason says which apps it wants paused, and an app is
 * unpaused only when no reason wants it any more. Used from the work and
 * the enforcement threads (internal #463), so one change at a time.
 */
class PauseLedger(
    private val store: PauseStore,
    private val gate: AppGate,
    private val installs: Installs,
    /** Told after each change, outside this class's lock (single-app mode, internal #716). */
    private val changed: () -> Unit,
) {

    enum class Reason(val key: String) {
        APPROVALS("approvals"),
        SCREEN_TIME("screen_time"),
        LIMITS("limits"),
        PARENT("parent"),
    }

    /** The apps `reason` holds paused now. */
    @Synchronized
    fun held(reason: Reason): Set<String> = store.held(reason)

    /** Apps Android refused to pause, while on the install it refused; they are always allowed. */
    @Synchronized
    fun unpausable(): Set<String> = marks().packages(installs::installedAt)

    /** Every app some reason holds paused now. */
    @Synchronized
    fun paused(): Set<String> = Reason.values().flatMap { held(it) }.toSet()

    /** Makes `packages` the apps `reason` holds paused. Answers the ones Android won't pause. */
    fun hold(reason: Reason, packages: Set<String>): Set<String> {
        val refused = change(reason, packages)

        changed()
        return refused
    }

    @Synchronized
    private fun change(reason: Reason, packages: Set<String>): Set<String> {
        val before = held(reason)
        val others = Reason.values().filter { it != reason }.flatMap { held(it) }.toSet()

        val refused = gate.pause(packages - before - others)
        gate.unpause(before - packages - others)

        store.saveHeld(reason, packages - refused)
        if (refused.isNotEmpty()) {
            store.saveUnpausable(marks().plus(refused, installs::installedAt).toStrings())
        }

        return refused
    }

    /** Management is being removed: every app any reason held comes back. */
    @Synchronized
    fun release() {
        gate.unpause(Reason.values().flatMap { held(it) }.toSet())
        store.clear()
    }

    private fun marks(): UnpausableApps = UnpausableApps.from(store.unpausable())
}
