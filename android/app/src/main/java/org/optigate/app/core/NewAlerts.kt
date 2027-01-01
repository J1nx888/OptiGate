package org.optigate.app.core

/**
 * Whether the outbox holds an alert no check-in was asked for yet. A new
 * one is worth a check-in at once; one the box refused, or that couldn't
 * be sent, waits for the next regular one. Asked for again at every look,
 * a refused alert kept the phone checking in day and night (internal #819).
 *
 * Not thread-safe: the media watch's thread only.
 */
class NewAlerts {

    private var askedFor: Set<String> = emptySet()

    /** `waiting`: the ids in the outbox now; the new ones count as asked for from here on. */
    fun anyIn(waiting: Set<String>): Boolean {
        val fresh = waiting - askedFor
        askedFor = waiting

        return fresh.isNotEmpty()
    }
}
