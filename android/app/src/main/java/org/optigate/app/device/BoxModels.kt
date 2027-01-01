package org.optigate.app.device

import java.io.IOException
import org.optigate.app.core.ModelFile

/** One range of a model file from the box (internal #534, `GET safety/models/<sha256>`), signed like every request. */
class BoxModels(private val store: EnrolmentStore, private val link: BoxLink) {

    fun range(entry: ModelFile, range: LongRange): ByteArray {
        val enrolment = store.load() ?: throw IOException(NOT_ENROLLED)

        return link.to(enrolment).downloadRange("${BoxLink.SAFETY_MODELS}/${entry.sha256}", range)
    }

    private companion object {
        const val NOT_ENROLLED = "this phone isn't enrolled"
    }
}
