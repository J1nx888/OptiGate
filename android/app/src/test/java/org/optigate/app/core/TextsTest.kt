package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

private const val FRIEND = "Sam"

private fun record(alert: PhoneAlert): JSONObject = alert.toJson().getJSONObject("record")

private fun text(words: String, sentMs: Long, direction: Direction = Direction.IN, party: String = FRIEND) =
    TextMessage(MessageSource.SMS, direction, party, words, sentMs)

/** One text and who it was with (internal #535). */
class TextMessageTest {

    @Test
    fun aNumberIsOnePersonHoweverItIsWritten() {
        assertEquals(TextMessage.conversationOf("+1 (202) 555-0123"), TextMessage.conversationOf("2025550123"))
        assertEquals("sam", TextMessage.conversationOf(" Sam "))
    }

    @Test
    fun twoReadingsOfOneTextShareItsIdentity() {
        val fromDatabase = text("made-up  text one", 1_000)
        val fromScreen = TextMessage(MessageSource.SCREEN, Direction.IN, "sam", "made-up text one", 5_000)

        assertEquals(fromDatabase.identity(), fromScreen.identity())
        assertFalse(fromDatabase.identity() == text("made-up text one", 1_000, Direction.OUT).identity())
    }

    @Test
    fun itsStoredFormReadsBack() {
        val message = text("made-up text one", 1_000, Direction.OUT)
        val read = TextMessage.fromJson(JSONObject(message.toJson().toString()))

        assertEquals(message, read)
    }

    @Test
    fun aLineIsCutToWhatTheBoxTakes() {
        val line = text("a".repeat(TextMessage.MAX_TEXT + 1), 1_000).line()

        assertEquals(TextMessage.MAX_TEXT, line.getString("text").length)
        assertEquals(setOf("direction", "text", "sent_ms"), line.keys().asSequence().toSet())
    }
}

/** Judging a text and its alert (internal #535), on harmless made-up entries. */
class TextCheckTest {

    private val list = WordList.parse("violence\tpurple elephant\nprofanity\tfiddle\n")

    private fun check(off: Set<String> = emptySet()) = TextCheck(TextJudge(list, null, off)) { "alert-1" }

    @Test
    fun aCleanTextRaisesNothing() {
        assertNull(check().alert(text("made-up text one", 1_000), { emptyList() }, 2_000))
    }

    @Test
    fun aFlaggedTextAlertsWithTheMostSeriousFirstAndTheTextsBefore() {
        val before = (1..7).map { text("made-up text $it", it.toLong()) }
        val alert = check().alert(text("fiddle a purple elephant", 1_000), { before }, 2_000)

        assertNotNull(alert)
        alert!!

        assertEquals("other_flag", alert.toJson().getString("kind"))
        assertEquals("violence", alert.toJson().getString("category"))
        assertTrue(record(alert).getBoolean("message"))
        assertEquals(listOf("violence", "profanity"), List(2) { record(alert).getJSONArray("categories").getString(it) })
        assertEquals(PhoneAlert.MOST_BEFORE, record(alert).getJSONArray("before").length())
        assertEquals("made-up text 7", record(alert).getJSONArray("before").getJSONObject(4).getString("text"))
        assertFalse(record(alert).has("after"))
    }

    @Test
    fun aCategoryTurnedOffIsNotRaised() {
        assertNull(check(setOf("profanity")).alert(text("fiddle", 1_000), { emptyList() }, 2_000))
    }

    @Test
    fun theHistoryAlertsWithTheTextsAfterAtOnce() {
        val after = listOf(text("made-up text two", 2_000, Direction.OUT))
        val alert = check().alert(text("fiddle", 1_000), { emptyList() }, 3_000, setup = true, after = { after })!!

        assertEquals(1, record(alert).getJSONArray("after").length())
    }
}

/** A flagged text waiting for the texts after it (internal #535). */
class AfterWaitTest {

    private val list = WordList.parse("profanity\tfiddle\n")

    private val flagged = text("fiddle", 1_000)

    private val alert = TextCheck(TextJudge(list, null, emptySet())) { "alert-1" }.alert(flagged, { emptyList() }, 2_000)!!

    private val wait = AfterWait.of(alert, flagged, 2_000)

    @Test
    fun laterTextsOfTheSameConversationAreAddedUpToTwo() {
        val heard = wait
            .heard(text("made-up reply", 3_000, Direction.OUT))
            .heard(text("made-up text two", 4_000))
            .heard(text("made-up text three", 5_000))

        assertEquals(listOf("made-up reply", "made-up text two"), heard.after.map { it.text })
        assertTrue(heard.done(2_001))
    }

    @Test
    fun otherConversationsEarlierTextsAndTheFlaggedOneAgainAreLeftOut() {
        assertSame(wait, wait.heard(text("made-up text", 3_000, party = "Alex")))
        assertSame(wait, wait.heard(text("made-up text", 500)))
        assertSame(wait, wait.heard(TextMessage(MessageSource.NOTIFICATION, Direction.IN, FRIEND, "fiddle", 9_000)))

        val once = wait.heard(text("made-up reply", 3_000))

        assertSame(once, once.heard(TextMessage(MessageSource.SCREEN, Direction.IN, FRIEND, "made-up reply", 3_500)))
    }

    @Test
    fun itIsDoneWhenTheHourIsUp() {
        assertFalse(wait.done(2_000 + AfterWait.WAIT_MS - 1))
        assertTrue(wait.done(2_000 + AfterWait.WAIT_MS))
    }

    @Test
    fun itGoesAgainWithTheTextsAfterEvenNone() {
        assertEquals(0, record(wait.complete()).getJSONArray("after").length())
        assertEquals(alert.id, wait.complete().id)
    }

    @Test
    fun itsStoredFormReadsBack() {
        val heard = wait.heard(text("made-up reply", 3_000, Direction.OUT))
        val read = AfterWait.fromJson(JSONObject(heard.toJson().toString()))

        assertEquals(heard.after, read.after)
        assertEquals(heard.deadlineMs, read.deadlineMs)
        assertSame(read, read.heard(text("fiddle", 9_000)))
    }
}

/** Google Messages' screen and notifications (internal #535). */
class TextReadingTest {

    private val width = 1_000

    private val list = setOf("message_list")

    private fun bubble(words: String, top: Int, direction: Direction, viewId: String = MessagesScreen.BUBBLE) =
        if (direction == Direction.IN) {
            ScreenNode(viewId, words, 50, 400, top, false, list + "message_bubble_context")
        } else {
            ScreenNode(viewId, words, 600, 950, top, false, list + "message_bubble_context")
        }

    /** As Google Messages showed a conversation on Test-S23: the name is an unnamed text in the title row. */
    private fun screen(vararg bubbles: ScreenNode) =
        listOf(
            ScreenNode("top_app_bar_title_row", "", 100, 600, 0, false, setOf("top_app_bar")),
            ScreenNode("", FRIEND, 300, 600, 0, false, setOf("top_app_bar", MessagesScreen.TITLE_ROW)),
            ScreenNode(MessagesScreen.BUBBLE, "made-up 7:23 PM", 450, 550, 50, false, list + MessagesScreen.DIVIDER),
        ) + bubbles +
            ScreenNode(MessagesScreen.BUBBLE, "made-up draft", 0, 1_000, 2_000, true)

    @Test
    fun theScreenGivesWhoAndEachBubblesSideButNeverTheDividersOrTheTypingBox() {
        val thread = MessagesScreen(width).thread(screen(bubble("made-up hi", 200, Direction.OUT), bubble("made-up hey", 100, Direction.IN)))!!

        assertEquals(FRIEND, thread.party)
        assertEquals(listOf("made-up hey", "made-up hi"), thread.bubbles.map { it.text })
        assertEquals(listOf(Direction.IN, Direction.OUT), thread.bubbles.map { it.direction })
    }

    @Test
    fun aClassicViewIdWithItsAppCountsTheSame() {
        val classic = "${MessagesScreen.PACKAGE}:id/${MessagesScreen.BUBBLE}"
        val thread = MessagesScreen(width).thread(screen(bubble("made-up hey", 100, Direction.IN, classic)))!!

        assertEquals(listOf("made-up hey"), thread.bubbles.map { it.text })
    }

    @Test
    fun anotherScreenIsNoConversation() {
        val conversationList = listOf(
            ScreenNode("${MessagesScreen.PACKAGE}:id/conversation_name", FRIEND, 236, 551, 1_062, false),
            ScreenNode("${MessagesScreen.PACKAGE}:id/conversation_snippet", "made-up hey", 236, 896, 1_136, false),
        )

        assertNull(MessagesScreen(width).thread(listOf(bubble("made-up hey", 100, Direction.IN))))
        assertNull(MessagesScreen(width).thread(conversationList))
    }

    @Test
    fun openingAConversationOnlyNotesItAndNewBubblesComeWithTheOnesAbove() {
        val watch = ThreadWatch()
        val first = MessagesScreen(width).thread(screen(bubble("made-up one", 100, Direction.IN)))!!
        val later = MessagesScreen(width).thread(
            screen(bubble("made-up one", 100, Direction.IN), bubble("made-up two", 200, Direction.OUT), bubble("made-up one", 300, Direction.IN)),
        )!!

        assertTrue(watch.read(first, 1_000).isEmpty())

        val heard = watch.read(later, 2_000)

        assertEquals(listOf("made-up two", "made-up one"), heard.map { it.message.text })
        assertEquals(listOf("made-up one", "made-up two"), heard[1].before.map { it.text })
        assertTrue(watch.read(later, 3_000).isEmpty())
    }

    @Test
    fun aNotificationGivesItsNewestReceivedText() {
        val messages = listOf(
            NotifiedMessage(FRIEND, "made-up one", 1_000),
            NotifiedMessage(null, "made-up reply", 2_000),
            NotifiedMessage(FRIEND, "made-up two", 3_000),
        )

        val heard = NotificationText(null, false, messages).newest()!!

        assertEquals("made-up two", heard.message.text)
        assertEquals(FRIEND, (heard.message as TextMessage).party)
        assertEquals(listOf(Direction.IN, Direction.OUT), heard.before.map { (it as TextMessage).direction })
    }

    @Test
    fun aGroupIsNamedByItsTitleAndOnlyTheChildsOwnIsNothing() {
        val group = NotificationText("Made-up group", true, listOf(NotifiedMessage(FRIEND, "made-up one", 1_000))).newest()!!

        assertEquals("Made-up group", (group.message as TextMessage).party)
        assertNull(NotificationText(null, false, listOf(NotifiedMessage(null, "made-up reply", 1_000))).newest())
    }
}

/** What a heartbeat says about text access (internal #535). */
class TextReportTest {

    private val media = MediaAccessState(granted = true, readable = true, allFiles = true)

    @Test
    fun missingTextAccessIsDegradedWithEachReason() {
        val report = SafetyReport.of(media, texts = TextAccessState(granted = false, readable = false, screen = false))

        assertEquals(SafetyReport.State.DEGRADED, report.state)
        assertEquals(setOf(SafetyReport.Reason.NO_TEXTS, SafetyReport.Reason.NO_SCREEN), report.reasons)
    }

    @Test
    fun fullTextAccessAddsNothing() {
        val report = SafetyReport.of(media, texts = TextAccessState(granted = true, readable = true, screen = true))

        assertTrue(report.reasons.isEmpty())
    }
}
