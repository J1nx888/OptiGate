package org.optigate.app.core

import java.io.IOException
import java.security.SecureRandom
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class SetupEnrolmentTest {

    private val setup = SetupEnrolment { RecoveryCode.random(SecureRandom()) }

    private val started = mutableListOf<RecoveryCode>()

    private fun confirmed(): RecoveryCode {
        val code = setup.code()
        assertTrue(setup.confirm(code.shown()))
        return code
    }

    @Test
    fun showsTheSameCodeUntilEnrolled() {
        assertSame(setup.code(), setup.code())
    }

    @Test
    fun startsWithTheConfirmedCode() {
        val code = confirmed()

        assertEquals(SetupEnrolment.Start.STARTED, setup.start { started += it })
        assertEquals(listOf(code), started)
        assertTrue(setup.running())
    }

    @Test
    fun aSecondEnrolmentWaitsForTheFirst() {
        confirmed()
        setup.start { started += it }

        assertEquals(SetupEnrolment.Start.RUNNING, setup.start { started += it })
        assertEquals(1, started.size)
    }

    @Test
    fun needsTheCodeTypedBack() {
        setup.code()

        assertFalse(setup.confirm("not the code"))
        assertEquals(SetupEnrolment.Start.NOT_CONFIRMED, setup.start { started += it })
        assertTrue(started.isEmpty())
    }

    @Test
    fun aNewProcessHasNoConfirmedCode() {
        assertEquals(SetupEnrolment.Start.NOT_CONFIRMED, setup.start { started += it })
    }

    @Test
    fun aFailureKeepsTheCodeAndIsToldOnce() {
        val code = confirmed()
        setup.start { started += it }
        val failure = IOException("offline")

        setup.finish(failure)

        assertFalse(setup.running())
        assertSame(failure, setup.takeFailure())
        assertNull(setup.takeFailure())
        assertSame(code, setup.code())
        assertEquals(SetupEnrolment.Start.STARTED, setup.start { started += it })
    }

    @Test
    fun enrollingForgetsTheCode() {
        val code = confirmed()
        setup.start { started += it }

        setup.finish(null)

        assertNull(setup.takeFailure())
        assertEquals(SetupEnrolment.Start.NOT_CONFIRMED, setup.start { started += it })
        assertNotEquals(code.shown(), setup.code().shown())
    }
}
