package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Test

/** A start after a removal cut short finishes it instead of protecting the phone again. */
class RemovalProgressTest {

    @Test
    fun withoutARemovalTheStartProtectsAsUsual() {
        assertEquals(RemovalProgress.Next.NOTHING, RemovalProgress(started = false, owner = true).next())
        assertEquals(RemovalProgress.Next.NOTHING, RemovalProgress(started = false, owner = false).next())
    }

    @Test
    fun aRemovalCutShortWhileStillOwnerRunsAgain() {
        assertEquals(RemovalProgress.Next.RELEASE, RemovalProgress(started = true, owner = true).next())
    }

    @Test
    fun aRemovalCutShortAfterOwnerWasGivenUpOnlyFinishes() {
        assertEquals(RemovalProgress.Next.FINISH, RemovalProgress(started = true, owner = false).next())
    }
}
