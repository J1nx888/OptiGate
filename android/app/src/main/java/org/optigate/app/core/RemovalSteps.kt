package org.optigate.app.core

/**
 * How a removal goes on when a step fails (internal #819): the box is told as
 * best it can be, and no step keeps the ones after it from running. Only
 * what the device owner alone can undo must have worked before the app
 * gives that up; otherwise the whole release runs again later.
 */
class RemovalSteps(private val failed: (String, Exception) -> Unit) {

    private var owed: Exception? = null

    /** Marked first: a phone that dies while it tells the box finishes the release at its next start. */
    fun run(mark: () -> Unit, tellBox: () -> Unit, release: () -> Unit) {
        mark()
        attempt("telling the box", tellBox)
        release()
    }

    /** A failure is only logged. */
    fun attempt(what: String, step: () -> Unit) {
        failureOf(what, step)
    }

    /** One only the device owner can do; `checkNothingOwed` throws when it failed. */
    fun need(what: String, step: () -> Unit) {
        val failure = failureOf(what, step)
        owed = owed ?: failure
    }

    fun checkNothingOwed() {
        owed?.let { throw it }
    }

    private fun failureOf(what: String, step: () -> Unit): Exception? =
        try {
            step()
            null
        } catch (e: Exception) {
            failed(what, e)
            e
        }
}
