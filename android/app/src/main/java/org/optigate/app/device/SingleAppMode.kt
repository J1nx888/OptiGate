package org.optigate.app.device

import org.optigate.app.core.SingleApp

/**
 * Single-app mode (internal #716): the phone's owner pins the phone to one app
 * to hand it to a younger child. Calls always work; it has no timer. It
 * ends with the phone's own PIN or fingerprint on the single-app screen,
 * a parent's code, the dashboard's End, a restart, or when the app is
 * paused (a parent's pause or lock, bedtime, downtime, a limit). Ended
 * with no one at the phone to see it, the screen locks, so the child is
 * left at the phone's lock screen. Taken before PauseLedger's lock, as
 * PhoneChanges says.
 */
class SingleAppMode(
    private val store: SingleAppStore,
    private val lockTask: LockTask,
    private val calls: () -> Set<String>,
    private val paused: () -> Set<String>,
    private val wallClock: () -> Long,
    private val changed: () -> Unit,
) {

    fun current(): SingleApp? = store.last()?.takeIf { it.active() }

    /** The one on, or the last that ended, for the heartbeat. */
    fun last(): SingleApp? = store.last()

    /** Allows the app; the single-app screen then pins it. */
    @Synchronized
    fun start(packageName: String) {
        check(current() == null) { "single-app mode is already on" }
        check(packageName !in paused()) { "that app is paused" }

        try {
            lockTask.allow(packageName, calls())
        } catch (e: RuntimeException) {
            lockTask.release()
            throw e
        }

        store.save(SingleApp(packageName, wallClock()))
        changed()
    }

    /** Management is being removed: ends it and forgets it, so a phone enrolled again starts with none. */
    @Synchronized
    fun lift() {
        end(SingleApp.Ending.REMOVED)
        store.clear()
    }

    @Synchronized
    fun end(how: SingleApp.Ending) {
        val on = current() ?: return

        lockTask.release()
        store.save(on.ended(wallClock(), how))

        if (how.awayFromOwner) {
            lockTask.lockScreen()
        }

        changed()
    }

    /** On every start of the app's process: a pin that's gone means the phone restarted. */
    @Synchronized
    fun restarted() {
        if (current() != null && !lockTask.pinned()) {
            end(SingleApp.Ending.STOPPED)
        }
    }

    /** After any change to which apps are paused. */
    @Synchronized
    fun pausesChanged() {
        val on = current() ?: return

        if (on.packageName in paused()) {
            end(SingleApp.Ending.PAUSED)
        }
    }

    /**
     * The box's policy: `endStartMs` names the one a parent ended on the
     * dashboard by its start, so an older ask never ends a newer one.
     */
    @Synchronized
    fun boxAnswered(endStartMs: Long?) {
        if (endStartMs != null && current()?.startMs == endStartMs) {
            end(SingleApp.Ending.FROM_DASHBOARD)
        }
    }
}
