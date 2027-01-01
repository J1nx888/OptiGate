package org.optigate.app.device

import org.optigate.app.core.DebugWindow

/**
 * USB debugging for the hour a parent opened it (internal #549): opened when the
 * box's policy names a window, locked again by the phone's own alarm at its
 * end, at every start once it has passed, and when the box stops naming it.
 * Locking never waits for the box. A change is reported at once (`changed`),
 * so the device page shows it within seconds.
 */
class Debugging(
    private val store: DebugStore,
    private val gate: DebugGate,
    private val policy: PhonePolicy,
    private val alarm: WakeAlarm,
    private val wallClock: () -> Long,
    private val changed: () -> Unit,
) {

    /** `boxEndMs`: the end the box sent, or null for none. */
    @Synchronized
    fun check(boxEndMs: Long?) {
        store.save(DebugWindow.next(store.window(), boxEndMs, wallClock()))
        apply()
    }

    /** On every start, at the alarm and after a check-in: open while the window lasts, otherwise locked. */
    @Synchronized
    fun apply() {
        val wasOpen = policy.debuggingAllowed()
        val window = store.window()

        if (window != null && gate.open()) {
            if (!wasOpen) {
                policy.allowDebugging()
            }

            alarm.at(window.endMs)
        } else {
            alarm.cancel()

            if (wasOpen) {
                policy.lockDebugging()
            }
        }

        if (policy.debuggingAllowed() != wasOpen) {
            changed()
        }
    }

    fun open(): Boolean = policy.debuggingAllowed()

    /** Management is removed: PhonePolicy.release lifts the rest. */
    @Synchronized
    fun lift() {
        store.save(null)
        alarm.cancel()
    }
}
