package org.optigate.app.core

import org.json.JSONObject

/** Whether the child sent a text or received it (internal #535). */
enum class Direction(val key: String) {
    IN("in"),
    OUT("out"),
    ;

    companion object {
        fun of(key: String): Direction = entries.first { it.key == key }
    }
}

/** Where a text was read: the SMS database, Google Messages' screen, or its notification (design note 11.1). */
enum class MessageSource(val key: String) {
    SMS("sms"),
    MMS("mms"),
    SCREEN("screen"),
    NOTIFICATION("notification"),
    ;

    companion object {
        fun of(key: String): MessageSource = entries.first { it.key == key }
    }
}

/**
 * One text message (internal #535, design note 11.1): who it was with, as a
 * contact's name or a number, whether the child sent or received it,
 * when, and its words. `conversation` is the same for that person
 * however the text was read, so a text seen twice alerts once.
 */
data class TextMessage(
    val source: MessageSource,
    val direction: Direction,
    val party: String,
    override val text: String,
    override val sentMs: Long,
) : Said {

    val conversation: String = conversationOf(party)

    /** The other person is saved in the phone's contacts: the readers show a contact by name, anyone else by number. */
    val fromContact: Boolean = !isNumber(party)

    override val thread: String
        get() = conversation

    init {
        require(party.isNotBlank()) { "a text is with someone" }
        require(sentMs >= 0) { "a text's time is the phone's, in milliseconds" }
    }

    override fun line(): JSONObject =
        JSONObject()
            .put("direction", direction.key)
            .put("text", text.take(MAX_TEXT))
            .put("sent_ms", sentMs)

    override fun toJson(): JSONObject =
        line()
            .put("source", source.key)
            .put("party", party)

    /** What two readings of one text share: who, which way, and its words without their spacing. */
    override fun identity(): String = listOf(conversation, direction.key, Said.words(text)).joinToString(Said.SEPARATOR)

    override fun reader(): String = source.key

    override fun alert(
        id: String,
        categories: List<String>,
        before: List<Said>,
        foundMs: Long,
        setup: Boolean,
        after: List<Said>?,
    ): PhoneAlert = PhoneAlert.message(id, this, categories, before, foundMs, setup, after)

    companion object {
        /** The box takes no more (dashboard/services/safety_findings.py). */
        const val MAX_TEXT = 512

        /** The national part of a number: "+1 (202) 555-0123" and "2025550123" are one person. */
        private const val NATIONAL_DIGITS = 10

        private val NUMBER = Regex("[+()\\-.\\s\\d]+")

        fun fromJson(json: JSONObject): TextMessage =
            TextMessage(
                MessageSource.of(json.getString("source")),
                Direction.of(json.getString("direction")),
                json.getString("party"),
                json.getString("text"),
                json.getLong("sent_ms"),
            )

        fun conversationOf(party: String): String {
            val trimmed = party.trim()

            return if (isNumber(trimmed)) {
                trimmed.filter { it.isDigit() }.takeLast(NATIONAL_DIGITS)
            } else {
                trimmed.lowercase()
            }
        }

        private fun isNumber(party: String): Boolean = party.trim().let { NUMBER.matches(it) && it.any { char -> char.isDigit() } }
    }
}
