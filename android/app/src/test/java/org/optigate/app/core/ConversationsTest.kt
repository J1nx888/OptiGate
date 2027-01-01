package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

private const val CONTACT = "Sam"
private const val STRANGER = "+1 202 555 0123"
private const val SENT_MS = 1_000L
private const val NOW_MS = 9_000L

/** Unit embeddings along two axes: a text is near a sign when it points the same way. */
private val GROOMING_AXIS = floatArrayOf(1f, 0f)
private val BULLYING_AXIS = floatArrayOf(0f, 1f)

private fun text(words: String, party: String = CONTACT, sentMs: Long = SENT_MS, direction: Direction = Direction.IN) =
    TextMessage(MessageSource.SMS, direction, party, words, sentMs)

private fun signs() =
    WarningSigns(
        listOf(
            WarningSigns.Sign(SafetyCategory.GROOMING, GROOMING_AXIS),
            WarningSigns.Sign(SafetyCategory.BULLYING, BULLYING_AXIS),
        ),
    )

/** An embedding at `closeness` to the grooming sign, the rest towards bullying. */
private fun towardsGrooming(closeness: Float): FloatArray =
    floatArrayOf(closeness, kotlin.math.sqrt(1f - closeness * closeness))

/** The phone filter's signs and bars (internal #535 step 7, design note 11.5). */
class SignFilterTest {

    @Test
    fun eachFamilyIsAsCloseAsItsNearestSign() {
        val closeness = signs().closeness(towardsGrooming(0.8f))

        assertEquals(0.8f, closeness.getValue(SafetyCategory.GROOMING), 1e-6f)
        assertEquals(0.6f, closeness.getValue(SafetyCategory.BULLYING), 1e-6f)
    }

    @Test
    fun aContactTripsItOnlyAtTheHigherBar() {
        val filter = SignFilter(signs(), { towardsGrooming(0.72f) }, emptySet())

        assertEquals(emptySet<String>(), filter.risks(text("made-up text", CONTACT)))
        assertEquals(setOf(SafetyCategory.GROOMING), filter.risks(text("made-up text", STRANGER)))
    }

    @Test
    fun bothFamiliesTripWhenBothAreClose() {
        val filter = SignFilter(signs(), { floatArrayOf(0.8f, 0.8f) }, emptySet())

        assertEquals(SafetyCategory.CONVERSATIONS, filter.risks(text("made-up text")))
    }

    @Test
    fun aFamilyAParentTurnedOffNeverTrips() {
        val filter = SignFilter(signs(), { GROOMING_AXIS }, setOf(SafetyCategory.GROOMING))

        assertEquals(emptySet<String>(), filter.risks(text("made-up text")))
    }

    @Test
    fun searchesAndTextsWithoutWordsAreNeverEmbedded() {
        var embedded = 0
        val filter = SignFilter(signs(), { embedded++; GROOMING_AXIS }, emptySet())

        assertEquals(emptySet<String>(), filter.risks(text("😀 123")))
        assertEquals(emptySet<String>(), filter.risks(Search(Browser.CHROME, "google", "made-up search", SENT_MS)))
        assertEquals(0, embedded)
    }

    @Test
    fun aSignSpreadOverTheLastFewTextsTripsItJoined() {
        val joined = mutableListOf<String>()
        val embedding = { words: String ->
            if ("\n" in words) {
                joined.add(words)
                floatArrayOf(0.72f, 0.6f)
            } else {
                floatArrayOf(0.6f, 0.6f)
            }
        }
        val filter = SignFilter(signs(), embedding, emptySet())
        val before = listOf(text("made-up text 1", STRANGER), text("made-up text 2", STRANGER), text("made-up text 3", STRANGER))

        assertEquals(emptySet<String>(), filter.risks(text("made-up text 4", STRANGER)))
        assertEquals(setOf(SafetyCategory.GROOMING), filter.risks(text("made-up text 4", STRANGER), before))
        assertEquals(listOf("made-up text 2\nmade-up text 3\nmade-up text 4"), joined)
    }

    @Test
    fun aNumberIsntAContactButANameIs() {
        assertTrue(text("made-up text", CONTACT).fromContact)
        assertEquals(false, text("made-up text", STRANGER).fromContact)
    }

    @Test
    fun theSignsFileIsReadWithItsFamilies() {
        val parsed = WarningSigns.parse(
            """{"signs": [{"family": "grooming", "sign": "a", "embedding": [1, 0]}, {"family": "bullying", "sign": "b", "embedding": [0, 1]}]}""",
        )

        assertEquals(1f, parsed.closeness(BULLYING_AXIS).getValue(SafetyCategory.BULLYING), 1e-6f)
        assertThrows(IllegalArgumentException::class.java) {
            WarningSigns.parse("""{"signs": [{"family": "nudity", "sign": "a", "embedding": [1]}]}""")
        }
    }
}

/** A conversation as the box judges it (internal #535 step 7). */
class ConversationWindowTest {

    @Test
    fun theBodyHasTheLast20TextsOldestFirstAndTheFamiliesInTheBoxsOrder() {
        val before = (0 until 30).map { text("made-up text $it", sentMs = it.toLong(), direction = Direction.OUT) }
        val tripped = text("made-up text last", sentMs = NOW_MS)

        val body = JSONObject(ConversationWindow("w-1", tripped, before, SafetyCategory.CONVERSATIONS).body())
        val lines = body.getJSONArray("lines")

        assertEquals("w-1", body.getString("id"))
        assertEquals(CONTACT, body.getString("party"))
        assertEquals(ConversationWindow.MOST_BEFORE + 1, lines.length())
        assertEquals("made-up text 11", lines.getJSONObject(0).getString("text"))
        assertEquals("out", lines.getJSONObject(0).getString("direction"))
        assertEquals("made-up text last", lines.getJSONObject(lines.length() - 1).getString("text"))
        assertEquals(ConversationWindow.MOST_BEFORE, body.getInt("tripped"))
        assertEquals("[\"grooming\",\"bullying\"]", body.getJSONArray("risks").toString())
    }

    @Test
    fun laterTextsOfItsConversationJoinItAndTheOldestBeforeGiveWay() {
        val before = (0 until 19).map { text("made-up text $it", sentMs = it.toLong()) }
        var window = ConversationWindow("w-1", text("made-up text tripped", sentMs = SENT_MS), before, setOf(SafetyCategory.GROOMING))

        (1..3).forEach { window = window.heard(text("made-up text after $it", sentMs = SENT_MS + it), emptySet()) }

        val body = JSONObject(window.body())
        val lines = body.getJSONArray("lines")

        assertEquals(ConversationWindow.MOST_BEFORE + 1, lines.length())
        assertEquals(16, body.getInt("tripped"))
        assertEquals("made-up text 3", lines.getJSONObject(0).getString("text"))
        assertEquals("made-up text tripped", lines.getJSONObject(16).getString("text"))
        assertEquals("made-up text after 3", lines.getJSONObject(19).getString("text"))
    }

    @Test
    fun theTextThatTrippedItIsAlwaysSent() {
        var window = ConversationWindow("w-1", text("made-up text tripped"), listOf(text("made-up text 0", sentMs = 0)), setOf(SafetyCategory.GROOMING))

        (1..30).forEach { window = window.heard(text("made-up text after $it", sentMs = SENT_MS + it), emptySet()) }

        val body = JSONObject(window.body())

        assertEquals(0, body.getInt("tripped"))
        assertEquals("made-up text tripped", body.getJSONArray("lines").getJSONObject(0).getString("text"))
        assertEquals("made-up text after 19", body.getJSONArray("lines").getJSONObject(19).getString("text"))
    }

    @Test
    fun anotherConversationAnEarlierTextOrOneItHasLeavesItAsItIs() {
        val earlier = text("made-up text 0", sentMs = 0)
        val window = ConversationWindow("w-1", text("made-up text tripped"), listOf(earlier), setOf(SafetyCategory.GROOMING))
        val again = text("made-up  text tripped", sentMs = SENT_MS + 1).copy(source = MessageSource.NOTIFICATION)

        assertTrue(window.heard(text("made-up text", party = STRANGER, sentMs = SENT_MS + 1), emptySet()) === window)
        assertTrue(window.heard(text("made-up text older", sentMs = 0), emptySet()) === window)
        assertTrue(window.heard(earlier, emptySet()) === window)
        assertTrue(window.heard(again, emptySet()) === window)
        assertTrue(window.heard(Search(Browser.CHROME, "google", "made-up search", SENT_MS + 1), emptySet()) === window)
    }

    @Test
    fun aLaterTextThatTripsAnotherFamilyAddsIt() {
        val window = ConversationWindow("w-1", text("made-up text tripped"), emptyList(), setOf(SafetyCategory.GROOMING))
        val grown = window.heard(text("made-up text later", sentMs = SENT_MS + 1), setOf(SafetyCategory.BULLYING))

        assertEquals("[\"grooming\",\"bullying\"]", JSONObject(grown.body()).getJSONArray("risks").toString())
        assertTrue(window.heard(text("made-up text", sentMs = 0), setOf(SafetyCategory.GROOMING)) === window)
    }

    @Test
    fun aWaitingWindowIsKeptWithEverythingItWillSend() {
        val window = ConversationWindow("w-1", text("made-up text tripped", STRANGER), listOf(text("made-up text 0", STRANGER, sentMs = 0)), setOf(SafetyCategory.BULLYING))
            .heard(text("made-up text later", STRANGER, sentMs = SENT_MS + 1), emptySet())

        val kept = ConversationWindow.fromJson(JSONObject(window.toJson().toString()))

        assertEquals(window.id, kept.id)
        assertEquals(window.body(), kept.body())
    }

    @Test
    fun aLongTextIsCutToWhatTheBoxTakes() {
        val body = JSONObject(ConversationWindow("w-1", text("a".repeat(600)), emptyList(), setOf(SafetyCategory.BULLYING)).body())

        assertEquals(TextMessage.MAX_TEXT, body.getJSONArray("lines").getJSONObject(0).getString("text").length)
    }

    @Test
    fun aWindowNeedsAnIdAndRisksTheBoxJudges() {
        assertThrows(IllegalArgumentException::class.java) {
            ConversationWindow("not an id", text("made-up text"), emptyList(), setOf(SafetyCategory.GROOMING))
        }
        assertThrows(IllegalArgumentException::class.java) {
            ConversationWindow("w-1", text("made-up text"), emptyList(), emptySet())
        }
        assertThrows(IllegalArgumentException::class.java) {
            ConversationWindow("w-1", text("made-up text"), emptyList(), setOf(SafetyCategory.PROFANITY))
        }
    }
}

/** The outbox of windows, sent with a check-in (internal #535 step 7). */
class WindowSenderTest {

    private val waiting = mutableListOf(
        ConversationWindow.Waiting("w-1", "{}"),
        ConversationWindow.Waiting("w-2", "{}"),
    )

    private val sent = mutableListOf<String>()

    private var counted = 0

    private fun sender(post: (ByteArray) -> JSONObject?): WindowSender =
        WindowSender({ waiting.toList() }, post, { sent.add(it) }, { counted++ })

    @Test
    fun eachOneTheBoxHoldsLeavesTheOutboxAndIsCounted() {
        val ids = ArrayDeque(listOf("w-1", "w-2"))

        sender { JSONObject().put("received", ids.removeFirst()) }.send()

        assertEquals(listOf("w-1", "w-2"), sent)
        assertEquals(2, counted)
    }

    @Test
    fun aBusyBoxStopsTheRestUntilTheNextCheckIn() {
        assertThrows(BoxError::class.java) {
            sender { throw BoxError(503, "managed.safety.judge_busy", "busy") }.send()
        }

        assertEquals(emptyList<String>(), sent)
    }

    @Test
    fun oneTheBoxCanNeverTakeIsDroppedUncounted() {
        val answers = ArrayDeque(listOf<() -> JSONObject>({ throw BoxError(400, "validation.invalid", "bad") }, { JSONObject().put("received", "w-2") }))

        sender { answers.removeFirst()() }.send()

        assertEquals(listOf("w-1", "w-2"), sent)
        assertEquals(1, counted)
    }

    @Test
    fun anAnswerForAnotherWindowKeepsItForLater() {
        sender { JSONObject().put("received", "w-9") }.send()

        assertEquals(emptyList<String>(), sent)
    }
}
