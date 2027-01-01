package org.optigate.app.core

import java.io.IOException
import java.security.GeneralSecurityException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Test

/** A removal a parent asked for frees the phone, whatever the box answers and whichever step fails (internal #819). */
class RemovalStepsTest {

    private val done = mutableListOf<String>()

    private val failures = mutableListOf<String>()

    private val steps = RemovalSteps { what, _ -> failures += what }

    private fun run(tellBox: () -> Unit) {
        steps.run(mark = { done += "mark" }, tellBox = tellBox, release = { done += "release" })
    }

    @Test
    fun theRemovalIsMarkedBeforeTheBoxIsTold() {
        run { done += "tell" }

        assertEquals(listOf("mark", "tell", "release"), done)
    }

    @Test
    fun aBoxThatCantBeToldNeverKeepsThePhone() {
        val reasons = listOf(
            IOException("the answer was lost"),
            BoxError(403, "managed.unknown_phone", "This phone isn't managed by OptiGate."),
            GeneralSecurityException("the signing key can't be used"),
            NullPointerException("the signing key is gone"),
        )

        for (reason in reasons) {
            done.clear()
            run { throw reason }

            assertEquals(reason.toString(), listOf("mark", "release"), done)
        }
    }

    @Test
    fun aStepThatFailsDoesntStopTheNext() {
        steps.attempt("safety scanning") { throw IllegalStateException("the ledger is closed") }
        steps.attempt("the tunnel") { done += "tunnel" }
        steps.checkNothingOwed()

        assertEquals(listOf("safety scanning"), failures)
        assertEquals(listOf("tunnel"), done)
    }

    @Test
    fun whatOnlyTheOwnerCanUndoMustHaveWorked() {
        val first = SecurityException("not now")

        steps.need("hidden apps") { throw first }
        steps.need("paused apps") { throw IllegalStateException("nor this") }
        steps.need("restrictions") { done += "restrictions" }

        assertEquals(listOf("restrictions"), done)
        assertSame(first, assertThrows(SecurityException::class.java) { steps.checkNothingOwed() })
    }
}
