package org.optigate.app.core

import kotlin.concurrent.thread
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CodeTriesTest {

    private var kept = RecoveryTries.State()

    private var saves = 0

    /** Runs once, between a read of the count and what follows it. */
    private var afterRead: (() -> Unit)? = null

    private var now = 1_000L

    private var boot = 7

    private val tries = CodeTries(
        {
            kept.also {
                val meanwhile = afterRead
                afterRead = null
                meanwhile?.invoke()
            }
        },
        {
            kept = it
            saves += 1
        },
        { now },
        { boot },
    )

    @Test
    fun aTryCountsAsWrongBeforeItsCodeIsCompared() {
        assertTrue(tries.begin())

        // The app ended here finds it counted.
        assertEquals(1, kept.failures)
    }

    @Test
    fun aRightCodeStartsTheCountAgain() {
        repeat(RecoveryTries.FAILURES_PER_LOCKOUT) { assertTrue(tries.begin()) }
        tries.right()

        assertEquals(RecoveryTries.State(), kept)
        assertEquals(0, tries.lockedForMs())
    }

    @Test
    fun noCodeIsTriedDuringALockout() {
        repeat(RecoveryTries.FAILURES_PER_LOCKOUT) { tries.begin() }

        assertFalse(tries.begin())
        assertEquals(RecoveryTries.State(0, 1, now, boot), kept)
    }

    @Test
    fun onlyAChangeIsSaved() {
        tries.lockedForMs()
        tries.right()
        assertEquals(0, saves)

        repeat(RecoveryTries.FAILURES_PER_LOCKOUT) { tries.begin() }
        saves = 0
        boot += 1

        tries.lockedForMs()
        tries.lockedForMs()
        assertEquals(1, saves)
    }

    @Test
    fun twoTriesAtOnceBothCount() {
        var other: Thread? = null
        afterRead = {
            other = thread { tries.begin() }.also { it.join(WAIT_MS) }
        }

        tries.begin()
        other?.join()

        assertEquals(2, kept.failures)
    }

    private companion object {
        const val WAIT_MS = 200L
    }
}
