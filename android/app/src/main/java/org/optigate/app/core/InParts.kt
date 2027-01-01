package org.optigate.app.core

import org.json.JSONException

/**
 * Sends a list to the box in parts it takes, in order, each its own
 * request (internal #819). A part that fails holds up none of the others: one
 * the box can't read is halved until only the bad item is left out. What
 * wasn't taken stays with the caller for the next check-in. Without a
 * connection it stops: `post`'s IOException goes to the caller.
 */
class InParts<T>(
    private val most: Int,
    private val post: (List<T>) -> Unit,
    private val failed: (Exception) -> Unit,
) {

    init {
        require(most > 0) { "a part holds something" }
    }

    fun send(items: List<T>) = items.chunked(most).forEach { sendPart(it) }

    private fun sendPart(part: List<T>) {
        try {
            post(part)
        } catch (e: BoxError) {
            if (e.status == BAD_REQUEST && part.size > 1) {
                part.chunked((part.size + 1) / 2).forEach { sendPart(it) }
            } else {
                failed(e)
            }
        } catch (e: JSONException) {
            failed(e)
        }
    }

    private companion object {
        const val BAD_REQUEST = 400
    }
}
