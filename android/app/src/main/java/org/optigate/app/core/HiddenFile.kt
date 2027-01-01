package org.optigate.app.core

/**
 * A photo or video in a folder hidden from the media index by `.nomedia`
 * (internal #534, the internal design notes 4.2 #5), known by its path,
 * size and last change. `path` is relative to the shared storage's root.
 * `settled`: seen unchanged in two looks, so it's dealt with (found, or
 * there before scanning could see it); a file still being written or
 * moved isn't.
 */
class HiddenFile(
    val path: String,
    val sizeBytes: Long,
    val modifiedMs: Long,
    val mimeType: String,
    val settled: Boolean = false,
) {

    init {
        require(path.isNotEmpty()) { "a hidden file needs its path" }
        require(sizeBytes >= 0 && modifiedMs >= 0) { "negative hidden file field" }
    }

    val key: String = "$PREFIX$path"

    fun sameAs(other: HiddenFile): Boolean = sizeBytes == other.sizeBytes && modifiedMs == other.modifiedMs

    fun settled(): HiddenFile = HiddenFile(path, sizeBytes, modifiedMs, mimeType, settled = true)

    fun found(foundMs: Long): FoundItem =
        FoundItem(
            key, FoundItem.Source.HIDDEN, foundMs, path.substringAfterLast(FOLDER), sizeBytes, mimeType,
            path.substringBeforeLast(FOLDER, ""), "",
        )

    companion object {
        private const val PREFIX = "hidden:"
        private const val FOLDER = "/"

        /** The path a found hidden item's key names; null for an index item's. */
        fun pathOf(key: String): String? = if (key.startsWith(PREFIX)) key.removePrefix(PREFIX) else null
    }
}
