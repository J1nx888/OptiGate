package org.optigate.app.core

/**
 * The setup page's recovery code and enrolment, kept for the app's process
 * rather than the screen's (internal #463): turning the phone restarts the screen,
 * which must neither show a new code nor let a second enrolment start beside
 * the one running. Only in memory: the code is never saved or sent.
 *
 * `newCode` makes a code when one is first shown, or after an enrolment
 * succeeded.
 */
class SetupEnrolment(private val newCode: () -> RecoveryCode) {

    private var code: RecoveryCode? = null

    private var confirmed = false

    private var running = false

    private var failure: Throwable? = null

    /** The code the setup page shows. */
    @Synchronized
    fun code(): RecoveryCode = code ?: newCode().also { code = it }

    /** The parent typed the code back; true when it matches the one shown. */
    @Synchronized
    fun confirm(typed: String): Boolean {
        confirmed = code?.matches(typed) == true
        return confirmed
    }

    enum class Start { STARTED, RUNNING, NOT_CONFIRMED }

    @Synchronized
    fun running(): Boolean = running

    /**
     * Starts an enrolment with the confirmed code, which `started` is given.
     * Not when one is running, nor without a confirmed code, as after
     * Android ended the app's process while the scanner was open.
     */
    @Synchronized
    fun start(started: (RecoveryCode) -> Unit): Start {
        val confirmedCode = code.takeIf { confirmed }

        return when {
            running -> Start.RUNNING
            confirmedCode == null -> Start.NOT_CONFIRMED
            else -> {
                running = true
                failure = null
                started(confirmedCode)
                Start.STARTED
            }
        }
    }

    /** `failure` null: enrolled, and the code is forgotten. */
    @Synchronized
    fun finish(failure: Throwable?) {
        running = false
        this.failure = failure

        if (failure == null) {
            code = null
            confirmed = false
        }
    }

    /** What the last enrolment failed with, once, for whichever screen shows it. */
    @Synchronized
    fun takeFailure(): Throwable? = failure.also { failure = null }
}
