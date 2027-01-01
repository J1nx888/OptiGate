package org.optigate.app.device

import java.io.IOException
import org.json.JSONObject
import org.optigate.app.core.ChannelAnswer

/**
 * The held connection to the box (internal #532): one signed request the box
 * keeps open until a parent wants something from the phone now, such as
 * Locate now, or until it times out. Sent only from the channel's thread.
 */
class BoxChannel(
    private val store: EnrolmentStore,
    private val link: BoxLink,
) {

    private var seen = NOTHING_SEEN

    /** True when the box wants a check-in now. */
    fun listen(): Boolean {
        val enrolment = store.load() ?: return false
        val body = JSONObject()
            .put(ChannelAnswer.SEEN, seen)
            .toString()
            .toByteArray(Charsets.UTF_8)

        val json = link.to(enrolment).postHeld(BoxLink.WAIT, body) ?: throw IOException(EMPTY_ANSWER)
        val answer = ChannelAnswer.from(json)
        seen = answer.seen

        return answer.checkIn
    }

    private companion object {
        const val NOTHING_SEEN = 0L
        const val EMPTY_ANSWER = "The box sent an empty answer."
    }
}
