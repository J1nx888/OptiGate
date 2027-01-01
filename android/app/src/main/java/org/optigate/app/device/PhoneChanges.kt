package org.optigate.app.device

/**
 * Held by the enforcement thread's tasks and by a removal while it releases
 * the phone (internal #463): an alarm then either finishes before management is
 * released or runs after, when there is nothing left to enforce, and never
 * pauses an app halfway through. Taken before any other lock (a class's own,
 * then PauseLedger's), so the two threads can't wait on each other.
 */
class PhoneChanges {

    fun <T> holding(change: () -> T): T = synchronized(this) { change() }
}
