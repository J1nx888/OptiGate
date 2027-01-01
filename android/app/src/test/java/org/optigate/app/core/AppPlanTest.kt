package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AppPlanTest {

    private val chat = InstalledApp("com.example.chat", "Chat", preloaded = false, pausable = true)
    private val game = InstalledApp("com.example.game", "Game", preloaded = false, pausable = true)
    private val video = InstalledApp("com.example.video", "Video", preloaded = true, pausable = true)
    private val dialer = InstalledApp("com.example.dialer", "Phone", preloaded = true, pausable = false)

    private val apps = listOf(chat, game, video, dialer)

    private fun list(
        approved: Set<String> = emptySet(),
        notApproved: Set<String> = emptySet(),
        on: Boolean = true,
    ) = ApprovalList(on, if (on) "0123456789abcdef" else ApprovalList.OFF, approved, notApproved)

    @Test
    fun pausesEveryAppWaitingForAParent() {
        val plan = AppPlan.of(list(approved = setOf(chat.packageName)), apps, emptySet(), emptySet())

        assertEquals(setOf(game.packageName, video.packageName), plan.pause)
        assertEquals(setOf(game.packageName, video.packageName), plan.waiting)
        assertTrue(plan.unpause.isEmpty())
    }

    @Test
    fun neverTouchesAnAppAndroidWontPause() {
        val plan = AppPlan.of(list(notApproved = setOf(dialer.packageName)), listOf(dialer), emptySet(), emptySet())

        assertTrue(plan.isEmpty())
    }

    @Test
    fun unpausesAnApprovedApp() {
        val plan = AppPlan.of(list(approved = setOf(game.packageName)), listOf(game), setOf(game.packageName), emptySet())

        assertEquals(setOf(game.packageName), plan.unpause)
        assertEquals(setOf(game.packageName), plan.approved)
        assertTrue(plan.pause.isEmpty())
    }

    @Test
    fun aPausedAppTurnedDownIsNotAnnouncedAsApproved() {
        val plan = AppPlan.of(list(notApproved = setOf(game.packageName)), listOf(game), setOf(game.packageName), emptySet())

        assertEquals(setOf(game.packageName), plan.uninstall)
        assertTrue(plan.approved.isEmpty())
    }

    @Test
    fun anAppTurnedDownStaysPausedUntilItIsGone() {
        // Android can refuse the uninstall (an active device admin): the app must not come back meanwhile.
        val plan = AppPlan.of(list(notApproved = setOf(game.packageName)), listOf(game), setOf(game.packageName), emptySet())

        assertTrue(plan.unpause.isEmpty())
        assertTrue(plan.pause.isEmpty())
    }

    @Test
    fun anAppTurnedDownIsPausedWhileItIsRemoved() {
        val plan = AppPlan.of(list(notApproved = setOf(game.packageName, video.packageName)), listOf(game, video), emptySet(), emptySet())

        assertEquals(setOf(game.packageName, video.packageName), plan.pause)
        // Not waiting for a parent: the child isn't told it is.
        assertTrue(plan.waiting.isEmpty())
    }

    @Test
    fun anUninstalledAppTurnedDownIsNoLongerHeld() {
        val plan = AppPlan.of(list(notApproved = setOf(game.packageName)), emptyList(), setOf(game.packageName), emptySet())

        assertEquals(setOf(game.packageName), plan.unpause)
        assertTrue(plan.uninstall.isEmpty())
        assertTrue(plan.approved.isEmpty())
    }

    @Test
    fun anAppAlreadyUnpausedIsNotAnnouncedAgain() {
        val plan = AppPlan.of(list(approved = setOf(game.packageName)), listOf(game), emptySet(), emptySet())

        assertTrue(plan.isEmpty())
        assertTrue(plan.approved.isEmpty())
    }

    @Test
    fun uninstallsAnInstalledAppTurnedDown() {
        val plan = AppPlan.of(list(notApproved = setOf(game.packageName)), listOf(game), emptySet(), emptySet())

        assertEquals(setOf(game.packageName), plan.uninstall)
        assertTrue(plan.hide.isEmpty())
    }

    @Test
    fun hidesAPreloadedAppTurnedDown() {
        val plan = AppPlan.of(list(notApproved = setOf(video.packageName)), listOf(video), emptySet(), emptySet())

        assertEquals(setOf(video.packageName), plan.hide)
        assertTrue(plan.uninstall.isEmpty())
    }

    @Test
    fun keepsAHiddenAppHidden() {
        val plan = AppPlan.of(
            list(notApproved = setOf(video.packageName)), listOf(video), setOf(video.packageName), setOf(video.packageName),
        )

        assertTrue(plan.isEmpty())
    }

    @Test
    fun unhidesAnAppApprovedLater() {
        val plan = AppPlan.of(
            list(approved = setOf(video.packageName)), listOf(video), setOf(video.packageName), setOf(video.packageName),
        )

        assertEquals(setOf(video.packageName), plan.unhide)
        assertEquals(setOf(video.packageName), plan.unpause)
    }

    @Test
    fun turningApprovalsOffBringsEverythingBack() {
        val plan = AppPlan.of(list(on = false), apps, setOf(game.packageName), setOf(video.packageName))

        assertEquals(setOf(game.packageName), plan.unpause)
        assertEquals(setOf(video.packageName), plan.unhide)
        assertTrue(plan.pause.isEmpty() && plan.hide.isEmpty() && plan.uninstall.isEmpty())
        // Approvals switched off is no parent's approval of each app.
        assertTrue(plan.approved.isEmpty())
    }

    @Test
    fun holdsNothingBackBeforeTheBoxAnswers() {
        assertTrue(AppPlan.of(null, apps, emptySet(), emptySet()).isEmpty())
    }
}
