package org.optigate.app.core

/**
 * Whether the 60-day setup scan may check its next photo now (internal #534
 * slice 3e): only while the phone is plugged in (owner, 2026-12-02), and
 * only while the photos waiting to be sent leave room for this one, so
 * none is left out.
 */
class SetupGate(private val plugged: () -> Boolean, private val room: (FoundItem) -> Boolean) {

    /** Why it waits for `next`; null when it may go on. */
    fun waiting(next: FoundItem): SetupProgress.Waiting? =
        when {
            !plugged() -> SetupProgress.Waiting.CHARGING
            !room(next) -> SetupProgress.Waiting.ROOM
            else -> null
        }
}
