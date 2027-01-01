package org.optigate.app.core

/**
 * How long parent options stay open after a correct code: ten minutes of
 * the phone's time since boot, and never across a restart of the app. It
 * remembers which code opened them, for the emergency bypass's log.
 *
 * Closing them, or leaving the app, ends the visit (internal #819): a code still
 * being checked then opens nothing, and a change still waiting its turn
 * isn't made, even once a parent opened the options again.
 */
class ParentUnlock(private val sinceBootMs: () -> Long) {

    /** One parent's stay, told from the next only by being another. */
    class Visit internal constructor()

    /** What a parent asked for wasn't done: the options are closed, or were meanwhile. */
    class Closed : IllegalStateException("a parent hasn't unlocked this")

    private var visit = Visit()

    private var checking = false

    private var openUntilMs = CLOSED

    private var openedWith: UnlockCode? = null

    /** The visit now; what a tap starts belongs to it. */
    @Synchronized
    fun visit(): Visit = visit

    /** A code typed in this visit is about to be checked; null while another is, or with the options open. */
    @Synchronized
    fun startCheck(): Visit? {
        if (checking || isOpen()) {
            return null
        }

        checking = true
        return visit
    }

    @Synchronized
    fun isChecking(): Boolean = checking

    @Synchronized
    fun isCurrent(visit: Visit): Boolean = visit === this.visit

    /** The check started in `visit` is over: `right`, the code that was, opens the options, unless the visit ended. */
    @Synchronized
    fun finishCheck(visit: Visit, right: UnlockCode?) {
        if (!isCurrent(visit)) {
            return
        }

        checking = false

        if (right != null) {
            openUntilMs = sinceBootMs() + OPEN_MS
            openedWith = right
        }
    }

    @Synchronized
    fun close() {
        visit = Visit()
        checking = false
        openUntilMs = CLOSED
        openedWith = null
    }

    @Synchronized
    fun isOpen(): Boolean = sinceBootMs() < openUntilMs

    /** Throws unless a parent unlocked the options in `visit` and is still there. */
    @Synchronized
    fun require(visit: Visit) {
        if (!isOpen() || !isCurrent(visit)) {
            throw Closed()
        }
    }

    /** The code that opened the options; throws unless they are open. */
    @Synchronized
    fun code(): UnlockCode = openedWith.takeIf { isOpen() } ?: throw Closed()

    private companion object {
        const val CLOSED = 0L
        const val OPEN_MS = 10L * 60L * 1000L
    }
}
