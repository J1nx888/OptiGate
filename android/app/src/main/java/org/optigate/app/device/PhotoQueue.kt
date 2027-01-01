package org.optigate.app.device

import org.optigate.app.core.OutgoingPhoto
import org.optigate.app.core.OutgoingVideo
import org.optigate.app.core.PhotoOrientation
import org.optigate.app.core.QueuedPhoto

/**
 * The photos waiting to go to the box (internal #534, design note 4.7): the
 * ledger says which, the vault holds them sealed. Sent only once the box
 * holds the alert, kept at most 72 hours. A flagged video (step 4c) waits
 * here too, one at a time, and is handed on only on Wi-Fi (`onWifi`),
 * after the photos.
 */
class PhotoQueue(
    private val ledger: SafetyLedger,
    private val vault: PhotoVault,
    private val clock: () -> Long,
    private val onWifi: () -> Boolean,
) {

    /** Seals it under its alert's id; null when there is no room, or it can't be sealed: the alert stays text only. */
    fun seal(id: String, outgoing: OutgoingPhoto): QueuedPhoto? {
        val photo = QueuedPhoto.of(id, outgoing.photo, clock())

        if (ledger.queuedBytes() + photo.sizeBytes > QueuedPhoto.MAX_QUEUED_BYTES) {
            return null
        }

        return photo.takeIf { vault.seal(it, outgoing.photo.bytes) }
    }

    /** A stripped video, sealed as `write` hands it on; null when it couldn't be, or is larger than the box takes. */
    @Suppress("UNUSED_PARAMETER")
    fun sealVideo(id: String, outgoing: OutgoingVideo, write: ((ByteArray) -> Unit) -> Unit): QueuedPhoto? {
        val sealed = vault.sealStream(id, write) ?: return null

        if (sealed.sizeBytes !in 1..QueuedPhoto.MAX_VIDEO_BYTES) {
            vault.destroy(id)
            return null
        }

        return QueuedPhoto(id, sealed.sizeBytes.toInt(), sealed.sha256, PhotoOrientation.UPRIGHT, clock(), video = true)
    }

    /** Sealed, but not for an alert after all. */
    fun discard(photo: QueuedPhoto) {
        vault.destroy(photo.id)
    }

    fun next(): QueuedPhoto? = ledger.nextPhoto(withVideo = onWifi())

    fun part(photo: QueuedPhoto, index: Int): ByteArray? = vault.part(photo, index)

    /** The copy goes first: a row left by a cut-off has nothing to open and is dropped at its next try. */
    fun done(photo: QueuedPhoto) {
        vault.destroy(photo.id)
        ledger.photoDone(photo.id)
    }

    /** Those never sent in time become alerts; a copy the ledger doesn't know, left by a cut-off, goes too. */
    fun expire() {
        ledger.expirePhotos(clock() - QueuedPhoto.KEPT_MS, clock())

        val known = ledger.queuedPhotos()

        vault.ids().filterNot { it in known }.forEach { vault.destroy(it) }
    }

    fun forget() {
        vault.clear()
    }
}
