package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppStatusesTest {

    private val chat = InstalledApp("com.example.chat", "chat", preloaded = false, pausable = true)
    private val game = InstalledApp("com.example.game", "Game", preloaded = false, pausable = true)
    private val video = InstalledApp("com.example.video", "Video", preloaded = true, pausable = true)
    private val dialer = InstalledApp("com.example.dialer", "Phone", preloaded = true, pausable = false)

    private val apps = listOf(chat, game, video, dialer)

    private fun list(approved: Set<String> = emptySet(), notApproved: Set<String> = emptySet(), on: Boolean = true) =
        ApprovalList(on, if (on) "0123456789abcdef" else ApprovalList.OFF, approved, notApproved)

    @Test
    fun groupsTheAppsByApproval() {
        val statuses = AppStatuses.of(
            list(approved = setOf(game.packageName, chat.packageName), notApproved = setOf(video.packageName)),
            apps,
        )

        assertTrue(statuses.on)
        assertEquals(listOf("chat", "Game"), statuses.approved.map { it.label })
        assertEquals(emptyList<String>(), statuses.waiting.map { it.label })
        assertEquals(listOf("Video"), statuses.notApproved.map { it.label })
    }

    @Test
    fun anAppWithNoDecisionWaits() {
        val statuses = AppStatuses.of(list(approved = setOf(chat.packageName)), apps)

        assertEquals(listOf("Game", "Video"), statuses.waiting.map { it.label })
    }

    @Test
    fun anAppAndroidWontPauseIsLeftOut() {
        val statuses = AppStatuses.of(list(), listOf(dialer))

        assertTrue(statuses.waiting.isEmpty() && statuses.approved.isEmpty())
    }

    @Test
    fun anUninstalledAppTurnedDownShowsByItsPackage() {
        val statuses = AppStatuses.of(list(notApproved = setOf("com.example.gone")), listOf(chat))

        assertEquals(listOf("com.example.gone"), statuses.notApproved.map { it.label })
        assertEquals(listOf("com.example.gone"), statuses.notApproved.map { it.packageName })
    }

    @Test
    fun nothingShowsWhileApprovalsAreOffOrUnknown() {
        assertFalse(AppStatuses.of(list(on = false), apps).on)
        assertFalse(AppStatuses.of(null, apps).on)
    }
}
