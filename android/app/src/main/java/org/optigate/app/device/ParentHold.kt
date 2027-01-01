package org.optigate.app.device

import org.optigate.app.core.Hold

/**
 * A parent's pause or lock on the phone (internal #449, #448): keeps the one the
 * box last sent, pauses the apps it calls for and tells the child. Paused,
 * only the apps bedtime leaves work; locked, only calls.
 */
class ParentHold(
    private val store: HoldStore,
    private val times: TimeStore,
    private val inventory: AppInventory,
    private val allowed: AlwaysAllowed,
    private val pauses: PauseLedger,
    private val notices: HoldNotices,
    private val overrides: PhoneOverrides,
) {

    /** After each heartbeat, with the hold its policy carried and the box's name for it. */
    @Synchronized
    fun check(hold: Hold?, since: String?) {
        store.save(hold, since)
        overrides.policyHeard()
        apply()
    }

    /** A parent ends it on the phone; the box hears which one. */
    @Synchronized
    fun end(nowMs: Long) {
        if (store.hold() == null) {
            return
        }

        overrides.endHold(store.since(), nowMs)
        apply()
    }

    /** The hold in force: none once a parent ended this one on the phone, though the box's policy still has it. */
    fun hold(): Hold? = if (overrides.holdEnded(store.since())) null else store.hold()

    /** Makes the phone match the hold; also at start and after an install. */
    @Synchronized
    fun apply() {
        val hold = hold()
        val paused = hold?.paused(inventory.apps(), times.plan(), allowed.packages(), allowed.calls()).orEmpty()

        pauses.hold(PauseLedger.Reason.PARENT, paused)
        notices.show(hold)
    }

    /** Management is being removed; PauseLedger unpauses the apps. */
    fun lift() {
        notices.clear()
        store.clear()
    }
}
