package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class UnpausableAppsTest {

    private val dialer = "com.example.dialer"
    private val game = "com.example.game"

    private val installs = mutableMapOf(dialer to 1_000L, game to 2_000L)

    private val installedAt: (String) -> Long? = { installs[it] }

    @Test
    fun keepsARefusedApp() {
        val marks = UnpausableApps.from(emptySet()).plus(setOf(dialer), installedAt)

        assertEquals(setOf(dialer), marks.packages(installedAt))
    }

    @Test
    fun aPackageNotInstalledIsNotMarked() {
        installs.remove(game)

        val marks = UnpausableApps.from(emptySet()).plus(setOf(game), installedAt)

        assertTrue(marks.packages(installedAt).isEmpty())
        assertTrue(marks.toStrings().isEmpty())
    }

    @Test
    fun anAppInstalledAgainIsTriedAgain() {
        val marks = UnpausableApps.from(emptySet()).plus(setOf(game), installedAt)

        installs[game] = 3_000L

        assertTrue(marks.packages(installedAt).isEmpty())
        assertTrue(marks.plus(emptySet(), installedAt).toStrings().isEmpty())
    }

    @Test
    fun survivesBeingKept() {
        val kept = UnpausableApps.from(emptySet()).plus(setOf(dialer, game), installedAt).toStrings()

        assertEquals(setOf("$dialer@1000", "$game@2000"), kept)
        assertEquals(setOf(dialer, game), UnpausableApps.from(kept).packages(installedAt))
    }

    @Test
    fun anOldMarkWithoutAnInstallTimeIsDropped() {
        val marks = UnpausableApps.from(setOf(dialer, "@5", "$game@soon"))

        assertTrue(marks.packages(installedAt).isEmpty())
    }
}
