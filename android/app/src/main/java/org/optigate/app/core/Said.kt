package org.optigate.app.core

import org.json.JSONObject

/**
 * Words the child sent, received or searched, as an alert carries them with
 * the words around them (internal #535): a text message, or a search. `thread` is
 * what those words belong to, a text's conversation or the child's
 * searches, and `identity` is the same for two readings of the same words.
 */
interface Said {

    val text: String

    val sentMs: Long

    val thread: String

    fun identity(): String

    /** Which reader read these words, as their reads are counted (design note 11.3). */
    fun reader(): String

    /** As an alert carries it among those before and after, its words cut to what the box takes. */
    fun line(): JSONObject

    /** As the phone keeps it while an alert waits for those after it. */
    fun toJson(): JSONObject

    /** The alert for these words, flagged for `categories`; one the 60-day history found has those after it already. */
    fun alert(
        id: String,
        categories: List<String>,
        before: List<Said>,
        foundMs: Long,
        setup: Boolean,
        after: List<Said>?,
    ): PhoneAlert

    companion object {
        /** Between the parts of an identity. */
        const val SEPARATOR = "\n"

        private val WHITESPACE = Regex("\\s+")

        /** Words without their spacing: two readings of the same words may space them differently. */
        fun words(text: String): String = text.split(WHITESPACE).filter { it.isNotEmpty() }.joinToString(" ")

        /** A search is kept with its browser; a text never has one. */
        fun fromJson(json: JSONObject): Said =
            if (json.has(Search.BROWSER)) Search.fromJson(json) else TextMessage.fromJson(json)
    }
}

/** Words as one reading found them, with those before them in their thread, oldest first. */
class HeardText(val message: Said, val before: List<Said>)
