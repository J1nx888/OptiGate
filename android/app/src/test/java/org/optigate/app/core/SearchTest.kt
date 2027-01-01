package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

private const val HOUR_MS = 60L * 60L * 1000L

private fun search(words: String, sentMs: Long, browser: Browser = Browser.CHROME) =
    Search(browser, SearchEngines.GOOGLE, words, sentMs)

/** Reading a submitted search out of what a browser shows (internal #535, design note 11.2). */
class SearchEnginesTest {

    private fun chrome(address: String): Search? = Browser.CHROME.search(address, 1_000)

    @Test
    fun chromesAddressBarGivesTheQuery() {
        val read = chrome("google.com/search?q=weather+in+boston&oq=weather+in+boston&gs_lcrp=EgZjaHJvbWU")

        assertEquals(search("weather in boston", 1_000), read)
    }

    @Test
    fun eachEngineReadsItsOwnParameter() {
        assertEquals("pancake recipe", chrome("https://www.bing.com/search?q=pancake%20recipe&form=QBLH")?.text)
        assertEquals("bing", chrome("https://www.bing.com/search?q=pancake")?.engine)
        assertEquals("pancake", chrome("duckduckgo.com/?q=pancake&ia=web")?.text)
        assertEquals("pancake", chrome("search.yahoo.com/search?p=pancake&fr=yfp")?.text)
        assertEquals("pancake", chrome("www.ecosia.org/search?method=index&q=pancake")?.text)
        assertEquals("pancake", chrome("search.brave.com/search?q=pancake")?.text)
        assertEquals("pancake", chrome("www.google.co.uk/search?q=pancake")?.text)
    }

    @Test
    fun anAddressThatIsNoResultsPageIsNoSearch() {
        assertNull(chrome("optigate.home"))
        assertNull(chrome("google.com/maps?q=boston"))
        assertNull(chrome("example.com/search?q=pancake"))
        assertNull(chrome("notgoogle.com/search?q=pancake"))
        assertNull(chrome("google.com/search?q=+"))
        assertNull(chrome("Search Google or type URL"))
        assertNull(chrome(""))
    }

    @Test
    fun theFirstValueCountsAndAnEscapedOneIsDecoded() {
        assertEquals("one", chrome("google.com/search?q=one&q=two")?.text)
        assertEquals("100%", chrome("google.com/search?q=100%25")?.text)
    }

    @Test
    fun anAddressChromeShowsUnescapedIsStillRead() {
        assertEquals("\"pancake recipe\"", chrome("google.com/search?q=\"pancake+recipe\"&oq=x")?.text)
        assertEquals("a|b {c}", chrome("google.com/search?q=a|b+{c}")?.text)
        assertEquals("100%", chrome("google.com/search?q=100%")?.text)
        assertEquals("https://example.com/x", chrome("google.com/search?q=https://example.com/x")?.text)
        assertEquals("pancake", chrome("HTTPS://Google.com:443/search?q=pancake#top")?.text)
    }

    @Test
    fun theGoogleAppShowsTheQueryItself() {
        assertEquals(search("pancake recipe", 1_000, Browser.GOOGLE_APP), Browser.GOOGLE_APP.search(" pancake recipe ", 1_000))
        assertNull(Browser.GOOGLE_APP.search("  ", 1_000))
    }

    @Test
    fun aBrowserIsKnownByItsPackage() {
        assertEquals(Browser.CHROME, Browser.showing("com.android.chrome"))
        assertNull(Browser.showing("com.google.android.apps.messaging"))
        assertNull(Browser.showing(null))
    }
}

/** One search, as kept and as an alert carries it (internal #535). */
class SearchTest {

    @Test
    fun theSameWordsInTheSameBrowserAreOneSearch() {
        assertEquals(search("Pancake  recipe", 1_000).identity(), search("pancake recipe", 9_000).identity())
        assertFalse(search("pancake", 1_000).identity() == search("pancake", 1_000, Browser.GOOGLE_APP).identity())
    }

    @Test
    fun noTextSharesTheSearchesThread() {
        val fromSomeoneNamedSearches = TextMessage(MessageSource.SMS, Direction.OUT, "Searches", "pancake", 1_000)

        assertFalse(search("pancake", 1_000).thread == fromSomeoneNamedSearches.thread)
        assertFalse(search("pancake", 1_000).identity() == fromSomeoneNamedSearches.identity())
    }

    @Test
    fun itsStoredFormReadsBackAsASearch() {
        val kept = search("pancake recipe", 1_000, Browser.GOOGLE_APP)

        assertEquals(kept, Said.fromJson(JSONObject(kept.toJson().toString())))
    }

    @Test
    fun aLineHasItsWordsTimeAndBrowser() {
        val line = search("a".repeat(TextMessage.MAX_TEXT + 1), 1_000).line()

        assertEquals(TextMessage.MAX_TEXT, line.getString("text").length)
        assertEquals(setOf("text", "sent_ms", "browser"), line.keys().asSequence().toSet())
    }
}

/** Which searches on screen are new, and those before them (internal #535). */
class SearchWatchTest {

    @Test
    fun aResultsPageReadAgainIsHandedOnOnce() {
        val watch = SearchWatch()

        assertNotNull(watch.read(search("pancake", 1_000), 1_000))
        assertNull(watch.read(search("pancake", 2_000), 2_000))
    }

    @Test
    fun theSearchesBeforeAreTheLastFiveOfTheHourFromAnyBrowser() {
        val watch = SearchWatch()

        (1..6).forEach { watch.read(search("made-up search $it", it * 1_000L), it * 1_000L) }
        watch.read(search("from the app", 7_000, Browser.GOOGLE_APP), 7_000)

        val heard = watch.read(search("made-up search 8", 8_000), 8_000)!!

        assertEquals(PhoneAlert.MOST_BEFORE, heard.before.size)
        assertEquals("made-up search 3", heard.before.first().text)
        assertEquals("from the app", heard.before.last().text)

        val later = watch.read(search("an hour on", 8_000 + HOUR_MS), 8_000 + HOUR_MS)!!

        assertTrue(later.before.isEmpty())
    }

    @Test
    fun aSearchMadeAgainWithinTheHourOrStillShownIsNotNew() {
        val watch = SearchWatch()

        watch.read(search("pancake", 1_000), 1_000)
        watch.read(search("waffle", 2_000), 2_000)

        assertNull(watch.read(search("pancake", 3_000), 3_000))
        assertNull(watch.read(search("pancake", 3_000 + HOUR_MS), 3_000 + HOUR_MS))

        val elsewhere = search("pancake", 3_000 + HOUR_MS, Browser.GOOGLE_APP)

        assertNotNull(watch.read(elsewhere, 3_000 + HOUR_MS))
    }
}

/** A flagged search's alert, and the searches after it (internal #535), on harmless made-up entries. */
class SearchAlertTest {

    private val check = TextCheck(TextJudge(WordList.parse("violence\tpurple elephant\n"), null, emptySet())) { "alert-1" }

    private val flagged = search("purple elephant facts", 2_000)

    private val before = listOf(search("made-up search", 1_000, Browser.GOOGLE_APP))

    private val alert = check.alert(flagged, { before }, 2_500)!!

    @Test
    fun aSearchNothingIsFoundInRaisesNoAlert() {
        assertNull(check.alert(search("pancake recipe", 1_000), { before }, 1_000))
    }

    @Test
    fun itsRecordSaysItIsASearch() {
        val json = alert.toJson()
        val record = json.getJSONObject("record")

        assertEquals("other_flag", json.getString("kind"))
        assertEquals("violence", json.getString("category"))
        assertTrue(record.getBoolean("search"))
        assertEquals("purple elephant facts", record.getString("text"))
        assertEquals("chrome", record.getString("browser"))
        assertEquals("google", record.getString("engine"))
        assertEquals("words", record.getString("flagged_by"))
        assertEquals("google_app", record.getJSONArray("before").getJSONObject(0).getString("browser"))
        assertFalse(record.has("after"))
        assertFalse(record.has("direction"))
    }

    @Test
    fun theTwoAfterAreLaterSearchesOfAnyBrowser() {
        val wait = AfterWait.of(alert, flagged, 2_500)
            .heard(TextMessage(MessageSource.SMS, Direction.IN, "Sam", "a text", 3_000))
            .heard(search("purple elephant facts", 3_500))
            .heard(search("made-up after", 4_000, Browser.GOOGLE_APP))
            .heard(search("made-up after two", 5_000))

        assertTrue(wait.done(5_000))

        val after = wait.complete().toJson().getJSONObject("record").getJSONArray("after")

        assertEquals(2, after.length())
        assertEquals("made-up after", after.getJSONObject(0).getString("text"))
    }

    @Test
    fun aWaitingSearchReadsBack() {
        val wait = AfterWait.of(alert, flagged, 2_500).heard(search("made-up after", 4_000))
        val read = AfterWait.fromJson(JSONObject(wait.toJson().toString()))

        assertEquals(wait.after, read.after)
        assertEquals(wait.thread, read.thread)
        assertSame(read, read.heard(search("purple elephant facts", 9_000)))
    }
}
