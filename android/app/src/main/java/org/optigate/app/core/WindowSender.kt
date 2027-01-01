package org.optigate.app.core

import org.json.JSONObject

/**
 * Sends the conversations the phone filter tripped on to the box, with a
 * check-in (internal #535 step 7, design note 11.5): oldest first, one request
 * each. One the box holds, or refuses as malformed, leaves the outbox; one
 * it can't take now (busy, no judge, offline) stops the rest until the next
 * check-in. `post` throws BoxError for a refusal and IOException offline.
 */
class WindowSender(
    private val waiting: () -> List<ConversationWindow.Waiting>,
    private val post: (ByteArray) -> JSONObject?,
    private val sent: (String) -> Unit,
    private val counted: () -> Unit,
) {

    fun send() {
        for (window in waiting()) {
            try {
                val answer = post(window.body.toByteArray()) ?: return

                if (ConversationWindow.received(answer) != window.id) {
                    return
                }

                sent(window.id)
                counted()
            } catch (refused: BoxError) {
                if (refused.status !in NEVER_TAKEN) {
                    throw refused
                }

                sent(window.id)
            }
        }
    }

    private companion object {
        const val BAD_REQUEST = 400
        const val TOO_LARGE = 413

        /** Malformed or too large: sending it again can't help. */
        val NEVER_TAKEN = setOf(BAD_REQUEST, TOO_LARGE)
    }
}
