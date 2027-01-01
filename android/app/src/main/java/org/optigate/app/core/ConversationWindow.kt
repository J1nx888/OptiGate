package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * One conversation the phone filter tripped on (internal #535 step 7, design
 * note 11.5), as the box judges it (`POST safety/conversations`): the text
 * that tripped it, up to 19 before it, and the later texts of its
 * conversation that came while it waited for a check-in, who it is with,
 * and which families tripped. Each window has an id of its own: the box
 * alerts once per id.
 */
class ConversationWindow(
    val id: String,
    private val message: TextMessage,
    private val before: List<Said>,
    private val risks: Set<String>,
    private val after: List<Said> = emptyList(),
) {

    init {
        require(ID.matches(id)) { "a window's id is a short word" }
        require(risks.isNotEmpty() && SafetyCategory.CONVERSATIONS.containsAll(risks)) { "risks the box judges" }
        require(after.size <= MOST_AFTER) { "at most $MOST_AFTER after" }
    }

    /**
     * With a later text of its conversation added while there is room,
     * never one it has, and with any families that text tripped; itself
     * when neither changes.
     */
    fun heard(said: Said, tripped: Set<String>): ConversationWindow {
        val later = said is TextMessage && said.conversation == message.conversation && said.sentMs >= message.sentMs
        val known = (before + message + after).any { it.identity() == said.identity() }
        val added = if (later && !known && after.size < MOST_AFTER) (after + said).sortedBy { it.sentMs } else after
        val risen = risks + (tripped intersect SafetyCategory.CONVERSATIONS)

        if (added.size == after.size && risen.size == risks.size) {
            return this
        }

        return ConversationWindow(id, message, before, risen, added)
    }

    /**
     * The request body, at most 20 texts of at most 512 characters each:
     * the texts after give way to none, the oldest before give way to them.
     * `tripped` is where the text that tripped the filter is.
     */
    fun body(): String {
        val shown = before.takeLast(MOST_BEFORE - after.size)

        return JSONObject()
            .put("id", id)
            .put("party", message.party.take(TextMessage.MAX_TEXT))
            .put("lines", JSONArray((shown + message + after).map { it.line() }))
            .put("tripped", shown.size)
            .put("risks", JSONArray(SafetyCategory.ORDER.filter { it in risks }))
            .toString()
    }

    /** As the phone keeps it while it waits, so later texts can join it. */
    fun toJson(): JSONObject =
        JSONObject()
            .put("id", id)
            .put("message", message.toJson())
            .put(BEFORE, JSONArray(before.map { it.toJson() }))
            .put(AFTER, JSONArray(after.map { it.toJson() }))
            .put(RISKS, JSONArray(SafetyCategory.ORDER.filter { it in risks }))

    /** A window as it waits on the phone: its id, and the request body. */
    class Waiting(val id: String, val body: String)

    companion object {
        /** The texts before the one that tripped the filter: 20 in all (dashboard/services/safety_conversations.py). */
        const val MOST_BEFORE = 19

        /** The later texts a waiting window takes: the one that tripped it is always sent. */
        const val MOST_AFTER = MOST_BEFORE

        /** A conversation is sent at most this often; one that trips again sooner waits for the hour. */
        const val EVERY_MS = 60L * 60L * 1000L

        /** One the box hasn't taken by then is dropped: what it would judge is a day old. */
        const val KEPT_MS = 24L * 60L * 60L * 1000L

        private const val BEFORE = "before"
        private const val AFTER = "after"
        private const val RISKS = "risks"

        /** The box's alert id is "conv-" and this (dashboard/services/safety_conversations.py). */
        private val ID = Regex("[A-Za-z0-9-]{1,48}")

        /** The id the box answers once it holds a window. */
        fun received(answer: JSONObject): String = answer.getString("received")

        fun fromJson(json: JSONObject): ConversationWindow {
            val before = json.getJSONArray(BEFORE)
            val after = json.getJSONArray(AFTER)
            val risks = json.getJSONArray(RISKS)

            return ConversationWindow(
                json.getString("id"),
                TextMessage.fromJson(json.getJSONObject("message")),
                List(before.length()) { Said.fromJson(before.getJSONObject(it)) },
                List(risks.length()) { risks.getString(it) }.toSet(),
                List(after.length()) { Said.fromJson(after.getJSONObject(it)) },
            )
        }
    }
}
