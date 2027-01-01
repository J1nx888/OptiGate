package org.optigate.app.device

/** Whether a USB debugging window is open now (internal #549): PhonePolicy leaves debugging alone while it is. */
class DebugGate(
    private val store: DebugStore,
    private val wallClock: () -> Long,
) {

    fun open(): Boolean = store.window()?.openAt(wallClock()) == true
}
