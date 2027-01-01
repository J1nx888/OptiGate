package org.optigate.app.core

/**
 * One row of Android's media index (internal #534, the internal design notes
 * 4.2): metadata only, never the file. `generation` is when the row last
 * changed, in the index's own count.
 */
class MediaRow(
    val collection: String,
    val id: Long,
    val name: String,
    val sizeBytes: Long,
    val pending: Boolean,
    val trashed: Boolean,
    val mimeType: String,
    val folder: String,
    val ownerPackage: String,
    val generation: Long,
) {

    init {
        require(collection.isNotEmpty()) { "a media row needs its collection" }
        require(id >= 0 && sizeBytes >= 0 && generation >= 0) { "negative media row field" }
    }

    /** Ids are unique only within a collection. */
    val key: String = "$collection$SEPARATOR$id"

    /** Written to the end: a new row is first pending with size 0, and pending can clear before the size is set. */
    fun finished(): Boolean = !pending && sizeBytes > 0

    fun found(foundMs: Long): FoundItem =
        FoundItem(key, FoundItem.Source.INDEX, foundMs, name, sizeBytes, mimeType, folder, ownerPackage)

    companion object {
        const val SEPARATOR = ":"
    }
}
