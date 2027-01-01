package org.optigate.app.device

import java.io.IOException
import org.json.JSONObject
import org.optigate.app.core.PhotoBox
import org.optigate.app.core.QueuedPhoto
import org.optigate.app.core.UploadProgress

/**
 * A flagged photo to the box (internal #534, `safety/media/<alert id>`):
 * announced, then in parts on the same connection, signed like every request.
 */
class BoxPhotos(private val store: EnrolmentStore, private val link: BoxLink) : PhotoBox {

    private var connection: BoxConnection? = null

    override fun announce(photo: QueuedPhoto): UploadProgress {
        val fresh = connect()

        connection = fresh

        return progress(photo, fresh.post(path(photo), photo.announcement()))
    }

    override fun send(photo: QueuedPhoto, index: Int, part: ByteArray): UploadProgress {
        val open = checkNotNull(connection) { "a photo is announced first" }

        return progress(photo, open.put("${path(photo)}/$index", part))
    }

    private fun connect(): BoxConnection {
        val enrolment = store.load() ?: throw IOException(NOT_ENROLLED)

        return link.to(enrolment)
    }

    private fun path(photo: QueuedPhoto): String = "${BoxLink.SAFETY_MEDIA}/${photo.id}"

    private fun progress(photo: QueuedPhoto, answer: JSONObject?): UploadProgress =
        UploadProgress(photo, answer ?: throw IOException(NO_ANSWER))

    private companion object {
        const val NOT_ENROLLED = "this phone isn't enrolled"
        const val NO_ANSWER = "the box sent an empty answer"
    }
}
