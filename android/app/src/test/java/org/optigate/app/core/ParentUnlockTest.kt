package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class ParentUnlockTest {

    private var now = 1_000L

    private val unlock = ParentUnlock { now }

    /** A right code, typed and checked in one visit. */
    private fun open(code: UnlockCode = UnlockCode.PARENT_CODE) = unlock.finishCheck(checkNotNull(unlock.startCheck()), code)

    @Test
    fun closedUntilOpened() {
        assertFalse(unlock.isOpen())
        assertThrows(IllegalStateException::class.java) { unlock.require(unlock.visit()) }
    }

    @Test
    fun staysOpenForTenMinutes() {
        open()

        now += 10L * 60L * 1000L - 1
        assertTrue(unlock.isOpen())

        now += 1
        assertFalse(unlock.isOpen())
    }

    @Test
    fun closesOnRequest() {
        open()
        unlock.close()

        assertFalse(unlock.isOpen())
    }

    @Test
    fun remembersWhichCodeOpenedIt() {
        assertThrows(IllegalStateException::class.java) { unlock.code() }

        open(UnlockCode.RECOVERY_CODE)
        assertEquals(UnlockCode.RECOVERY_CODE, unlock.code())

        unlock.close()
        assertThrows(IllegalStateException::class.java) { unlock.code() }
    }

    @Test
    fun aRightCodeOpensNothingOnceTheParentLeft() {
        val visit = checkNotNull(unlock.startCheck())
        unlock.close()

        unlock.finishCheck(visit, UnlockCode.PARENT_CODE)

        assertFalse(unlock.isOpen())
    }

    @Test
    fun aTapDuringACheckIsNoTry() {
        val visit = checkNotNull(unlock.startCheck())

        assertTrue(unlock.isChecking())
        assertNull(unlock.startCheck())

        unlock.finishCheck(visit, null)
        assertFalse(unlock.isChecking())
        assertNotNull(unlock.startCheck())
    }

    @Test
    fun aTapWithTheOptionsOpenIsNoTry() {
        open()

        assertNull(unlock.startCheck())
    }

    @Test
    fun aCheckLeftBehindDoesntEndTheNextOne() {
        val left = checkNotNull(unlock.startCheck())
        unlock.close()

        assertNotNull(unlock.startCheck())
        unlock.finishCheck(left, UnlockCode.PARENT_CODE)

        assertTrue(unlock.isChecking())
        assertFalse(unlock.isOpen())
    }

    @Test
    fun aChangeStillWaitingIsntMadeInTheNextVisit() {
        open()
        val visit = unlock.visit()
        unlock.require(visit)

        unlock.close()
        open()

        assertThrows(ParentUnlock.Closed::class.java) { unlock.require(visit) }
        unlock.require(unlock.visit())
    }
}
