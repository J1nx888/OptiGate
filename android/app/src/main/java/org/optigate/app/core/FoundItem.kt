package org.optigate.app.core

/**
 * A photo or video the phone found to check (internal #534,
 * the internal design notes 4.2): what the ledger keeps about it,
 * metadata only, and which models have checked it so far (`checks`, none
 * before the models arrive in slice 2c). `goneMs`: when it left the media
 * index unchecked; it's held a short while in case it turns up in a
 * Recycle bin (4.6) before it counts as deleted. `datedMs`: the file's own
 * date, for one the 60-day setup scan found among what was already on the
 * phone (slice 3e); null for one found new.
 */
class FoundItem(
    val key: String,
    val source: Source,
    val foundMs: Long,
    val name: String,
    val sizeBytes: Long,
    val mimeType: String,
    val folder: String,
    val ownerPackage: String,
    val checks: Set<String> = emptySet(),
    val goneMs: Long? = null,
    val datedMs: Long? = null,
) {

    init {
        require(key.isNotEmpty()) { "a found item needs its key" }
        require(foundMs >= 0 && sizeBytes > 0) { "a found item is finished and has a time" }
        require(datedMs == null || datedMs >= 0) { "a file's date is a time" }
    }

    /** The same file seen somewhere else, by name and size. */
    fun sameFile(other: FoundItem): Boolean = name == other.name && sizeBytes == other.sizeBytes

    /** Found again in a Recycle bin: still to check, since it was first found. */
    fun movedTo(copy: FoundItem): FoundItem =
        FoundItem(
            copy.key, copy.source, foundMs, copy.name, copy.sizeBytes, copy.mimeType, copy.folder, ownerPackage, checks,
            datedMs = datedMs,
        )

    /** One the setup scan found, of that date. */
    fun dated(fileMs: Long): FoundItem =
        FoundItem(key, source, foundMs, name, sizeBytes, mimeType, folder, ownerPackage, checks, goneMs, fileMs)

    /** The media index, or a hidden folder outside it (4.2 #5). */
    enum class Source(val key: String) {
        INDEX("index"),
        HIDDEN("hidden"),
        ;

        companion object {
            fun of(key: String): Source = entries.first { it.key == key }
        }
    }
}
