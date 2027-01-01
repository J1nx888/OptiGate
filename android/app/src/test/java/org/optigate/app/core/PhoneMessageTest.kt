package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A parent's messages as the box sends them, what the phone does with them, and its receipt (internal #532). */
class PhoneMessageTest {

    private val answer = JSONObject(
        """{"messages": [
            {"id": 7, "sender": "Dad", "text": "Bedtime", "sent_ms": 2000, "delivered": false},
            {"id": 3, "sender": "Mom", "text": "Dinner is ready\nCome down", "sent_ms": 1000, "delivered": true}
        ]}"""
    )

    @Test
    fun theBoxsListIsReadNewestFirst() {
        val messages = PhoneMessage.listFrom(answer)

        assertEquals(listOf(7L, 3L), messages.map { it.id })
        assertEquals("Dad", messages[0].sender)
        assertFalse(messages[0].delivered)
        assertEquals("Dinner is ready\nCome down", messages[1].text)
        assertTrue(messages[1].delivered)
    }

    @Test
    fun aSavedCopyReadsBackTheSame() {
        val messages = PhoneMessage.listFrom(answer)

        val again = PhoneMessage.listFrom(PhoneMessage.toJson(messages))

        assertEquals(messages.map { it.toJson().toString() }, again.map { it.toJson().toString() })
    }

    @Test
    fun aMessageThatCantBeReadIsLeftOutAndTheRestKept() {
        val emoji = "😀".repeat(EMOJI_COUNT)
        val answer = JSONObject()
            .put(
                "messages",
                JSONArray()
                    .put(JSONObject("""{"id": 0, "sender": "Mom", "text": "bad id", "sent_ms": 1, "delivered": false}"""))
                    .put(JSONObject().put("id", 5).put("sender", "Mom").put("text", emoji).put("sent_ms", 1).put("delivered", false))
                    .put(JSONObject("""{"id": 4, "sender": "Mom"}""")),
            )

        val messages = PhoneMessage.listFrom(answer)

        assertEquals(listOf(5L), messages.map { it.id })
        assertEquals(emoji, messages[0].text)
    }

    @Test
    fun theReceiptListsWhatWasShownReadAndBlocked() {
        val receipt = MessageReceipt(setOf(9L, 4L), setOf(4L), setOf(11L))

        val body = JSONObject(String(receipt.body(), Charsets.UTF_8))

        assertEquals("[4,9]", body.getJSONArray("delivered").toString())
        assertEquals("[4]", body.getJSONArray("opened").toString())
        assertEquals("[11]", body.getJSONArray("blocked").toString())
        assertTrue(MessageReceipt(emptySet(), emptySet(), emptySet()).marks().isEmpty())
    }

    @Test
    fun aLongReceiptGoesInPartsOldestFirst() {
        val all = MessageReceipt((1L..120L).toSet(), setOf(120L), setOf(121L))
        val sent = mutableListOf<MessageReceipt>()

        InParts<MessageReceipt.Mark>(MessageReceipt.MAX_PER_REQUEST, { sent.add(MessageReceipt.of(it)) }, {}).send(all.marks())

        assertEquals((1L..50L).toSet(), sent.first().delivered)
        assertEquals(3, sent.size)
        assertEquals(all.delivered, sent.flatMap { it.delivered }.toSet())
        assertEquals(all.opened, sent.last().opened)
        assertEquals(all.blocked, sent.last().blocked)
    }

    @Test
    fun newMessagesAreShownOldestFirstAndDelivered() {
        val messages = listOf(message(9), message(8), message(3, delivered = true))

        val arrivals = MessageArrivals.of(messages, shown = emptySet(), canShow = true)

        assertEquals(listOf(8L, 9L), arrivals.show.map { it.id })
        assertEquals(setOf(8L, 9L), arrivals.delivered)
        assertTrue(arrivals.blocked.isEmpty())
    }

    @Test
    fun aMessageShownBeforeIsNotShownAgainButStillReported() {
        val arrivals = MessageArrivals.of(listOf(message(9), message(8)), shown = setOf(8L), canShow = true)

        assertEquals(listOf(9L), arrivals.show.map { it.id })
        assertEquals(setOf(8L, 9L), arrivals.delivered)
    }

    @Test
    fun withNotificationsOffNothingIsShownAndTheBoxHearsSo() {
        val arrivals = MessageArrivals.of(listOf(message(9), message(8)), shown = setOf(8L), canShow = false)

        assertTrue(arrivals.show.isEmpty())
        assertEquals(setOf(8L), arrivals.delivered)
        assertEquals(setOf(9L), arrivals.blocked)
    }

    @Test
    fun thePolicySaysWhetherMessagesWait() {
        val policy = JSONObject("""{"version": 1, "remove": false, "messages": true}""")

        assertTrue(BoxPolicy.from(policy).messages)
        assertFalse(BoxPolicy.from(JSONObject("""{"version": 1, "remove": false}""")).messages)
    }

    private fun message(id: Long, delivered: Boolean = false) = PhoneMessage(id, "Mom", "hi", id, delivered)

    private companion object {
        /** Within the box's 280 characters, but 400 UTF-16 units. */
        const val EMOJI_COUNT = 200
    }
}
