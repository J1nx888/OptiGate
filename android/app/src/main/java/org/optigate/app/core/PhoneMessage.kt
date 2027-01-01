package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * A parent's message to this phone (internal #532), as the box sends it:
 * plain text and the name it is from; `delivered` once the phone said what
 * it did with it. The box limits the lengths; the notification wraps
 * whatever comes.
 */
class PhoneMessage(
    val id: Long,
    val sender: String,
    val text: String,
    val sentMs: Long,
    val delivered: Boolean,
) {

    init {
        require(id > 0) { "a message id is positive" }
        require(sender.isNotBlank()) { "a message has a sender" }
        require(text.isNotBlank()) { "a message has a text" }
        require(sentMs >= 0) { "a negative time" }
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put(ID, id)
            .put(SENDER, sender)
            .put(TEXT, text)
            .put(SENT_MS, sentMs)
            .put(DELIVERED, delivered)

    companion object {
        /** The box's answer to GET /messages, newest first. */
        fun listFrom(json: JSONObject): List<PhoneMessage> = listFrom(json.getJSONArray(MESSAGES))

        /** One message that can't be read is left out, so it can't hold back the others. */
        fun listFrom(array: JSONArray): List<PhoneMessage> =
            (0 until array.length()).mapNotNull { readable(array, it) }

        fun toJson(messages: List<PhoneMessage>): JSONArray =
            JSONArray().also { array -> messages.forEach { array.put(it.toJson()) } }

        private fun readable(array: JSONArray, index: Int): PhoneMessage? =
            try {
                from(array.getJSONObject(index))
            } catch (e: JSONException) {
                null
            } catch (e: IllegalArgumentException) {
                null
            }

        private fun from(json: JSONObject): PhoneMessage =
            PhoneMessage(
                json.getLong(ID),
                json.getString(SENDER),
                json.getString(TEXT),
                json.getLong(SENT_MS),
                json.getBoolean(DELIVERED),
            )

        private const val MESSAGES = "messages"
        private const val ID = "id"
        private const val SENDER = "sender"
        private const val TEXT = "text"
        private const val SENT_MS = "sent_ms"
        private const val DELIVERED = "delivered"
    }
}
