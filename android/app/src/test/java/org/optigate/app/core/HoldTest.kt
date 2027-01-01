package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class HoldTest {

    private val dialer = InstalledApp("com.example.dialer", "Phone", preloaded = true, pausable = true)
    private val texts = InstalledApp("com.example.sms", "Messages", preloaded = true, pausable = true)
    private val music = InstalledApp("com.example.music", "Music", preloaded = false, pausable = true)
    private val game = InstalledApp("com.example.game", "Game", preloaded = false, pausable = true)
    private val settings = InstalledApp("com.example.settings", "Settings", preloaded = true, pausable = false)

    private val apps = listOf(dialer, texts, music, game, settings)

    private val allowed = setOf(dialer.packageName, texts.packageName, "org.optigate.app")
    private val calls = setOf(dialer.packageName, "org.optigate.app")

    // Music is a bedtime app.
    private val plan = TimePlan("0123456789abcdef", emptyList(), setOf(music.packageName))

    @Test
    fun pauseLeavesWhatBedtimeLeaves() {
        assertEquals(setOf(game.packageName), Hold.PAUSE.paused(apps, plan, allowed, calls))
    }

    @Test
    fun lockLeavesOnlyCalls() {
        assertEquals(
            setOf(texts.packageName, music.packageName, game.packageName),
            Hold.LOCK.paused(apps, plan, allowed, calls),
        )
    }

    @Test
    fun readsThePolicysHold() {
        assertEquals(Hold.LOCK, Hold.from("lock"))
        assertNull(Hold.from(null))
    }

    @Test(expected = IllegalArgumentException::class)
    fun refusesAnUnknownHold() {
        Hold.from("wipe")
    }

    @Test
    fun aPolicyWithoutAHoldHasNone() {
        val before = JSONObject("""{"version": 1, "remove": false}""")
        val held = JSONObject("""{"version": 1, "remove": false, "hold": "pause"}""")
        val ended = JSONObject("""{"version": 1, "remove": false, "hold": null}""")

        assertNull(BoxPolicy.from(before).hold)
        assertEquals(Hold.PAUSE, BoxPolicy.from(held).hold)
        assertNull(BoxPolicy.from(ended).hold)
    }

    @Test
    fun thePolicyNamesItsHold() {
        val held = JSONObject("""{"version": 1, "remove": false, "hold": "pause", "hold_since": "2026-11-19T14:05:09Z"}""")
        val unnamed = JSONObject("""{"version": 1, "remove": false, "hold": "pause"}""")

        assertEquals("2026-11-19T14:05:09Z", BoxPolicy.from(held).holdSince)
        assertNull(BoxPolicy.from(unnamed).holdSince)
    }
}
