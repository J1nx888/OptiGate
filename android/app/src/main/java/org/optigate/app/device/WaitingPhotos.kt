package org.optigate.app.device

import org.optigate.app.core.PhotoSource
import org.optigate.app.core.QueuedPhoto

/** The queued photos as the uploader sees them: none while the phone is locked or scanning is off. */
class WaitingPhotos(private val watch: MediaWatch) : PhotoSource {

    override fun next(): QueuedPhoto? = watch.withPhotos { it.next() }

    override fun part(photo: QueuedPhoto, index: Int): ByteArray? = watch.withPhotos { it.part(photo, index) }

    override fun done(photo: QueuedPhoto) {
        watch.withPhotos { it.done(photo) }
    }
}
