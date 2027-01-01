package org.optigate.app.spike

/**
 * One row of Android's media index, as the spike sees it (internal #534 spike,
 * the internal design notes section 12). Never the file's content.
 */
class MediaItem(
    val collection: String,
    val id: Long,
    val relativePath: String,
    val ownerPackage: String,
    val mimeType: String,
    val sizeBytes: Long,
    val addedMs: Long,
    val generation: Long,
    val trashed: Boolean,
    val pending: Boolean,
) {

    init {
        require(collection.isNotEmpty()) { "a media item needs its collection" }
        require(id >= 0 && sizeBytes >= 0 && addedMs >= 0 && generation >= 0) { "negative media item field" }
    }

    /** Ids are only unique within a collection. */
    val key: String = "$collection$KEY_SEPARATOR$id"

    private companion object {
        const val KEY_SEPARATOR = ":"
    }
}
