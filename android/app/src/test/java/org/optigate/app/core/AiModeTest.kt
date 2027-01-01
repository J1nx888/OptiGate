package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** AI Mode's questions (internal #535, design note 11.4), from the labels measured on Test-S23 2026-12-05. */
class AiModeTest {

    @Test
    fun aReplysLabelNamesItsQuestion() {
        assertEquals("banjo tuning for beginners", AiModeReply.question("AI Mode reply for banjo tuning for beginners"))
    }

    @Test
    fun otherTextIsNoQuestion() {
        assertNull(AiModeReply.question("AI Mode Conversation: banjo history"))
        assertNull(AiModeReply.question("Banjo History at Amazon - Banjo History - Amazing Deals and Discounts"))
        assertNull(AiModeReply.question("AI Mode"))
        assertNull(AiModeReply.question("AI Mode reply for   "))
    }

    @Test
    fun aQuestionIsASearchInItsBrowser() {
        val asked = Browser.GOOGLE_APP.asked("  banjo history ", 1_000)

        assertEquals(Search(Browser.GOOGLE_APP, SearchEngines.GOOGLE, "banjo history", 1_000), asked)
        assertNull(Browser.CHROME.asked(" ", 1_000))
    }

    @Test
    fun theSameWordsAsTheAddressAreTheSameSearch() {
        val fromAddress = Browser.CHROME.search("google.com/search?q=mandolin+history&udm=50&mstk=AUtEx", 1_000)
        val fromLabel = Browser.CHROME.asked("mandolin history", 2_000)

        assertEquals(fromAddress?.identity(), fromLabel?.identity())
    }

    @Test
    fun theGoogleAppShowsAiModeWithItsHeaderOnly() {
        assertTrue(Browser.GOOGLE_APP.mayShowAiMode(null, aiModeHeader = true))
        assertFalse(Browser.GOOGLE_APP.mayShowAiMode("banjo history", aiModeHeader = false))
    }

    @Test
    fun chromeShowsAiModeOnAGoogleSearchOnly() {
        assertTrue(Browser.CHROME.mayShowAiMode("google.com/search?q=mandolin+history&mstk=AUtEx", aiModeHeader = false))
        assertFalse(Browser.CHROME.mayShowAiMode("www.bing.com/search?q=mandolin", aiModeHeader = false))
        assertFalse(Browser.CHROME.mayShowAiMode("youtube.com/watch?v=abc", aiModeHeader = false))
        assertFalse(Browser.CHROME.mayShowAiMode(null, aiModeHeader = true))
    }

    @Test
    fun anAddressBarShowsItsEngine() {
        assertEquals("google", SearchEngines.engineShowing("www.google.co.uk/search?q=pancake"))
        assertEquals("bing", SearchEngines.engineShowing("https://www.bing.com/search?q=pancake"))
        assertNull(SearchEngines.engineShowing("example.com/search?q=pancake"))
    }
}
