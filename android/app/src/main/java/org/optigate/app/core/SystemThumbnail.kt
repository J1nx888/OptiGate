package org.optigate.app.core

/**
 * Android's own thumbnail of an item in its media index (internal #534, found on
 * Test-S23 2026-11-28): a `.thumbnails` folder, a file named after the
 * item's id. It's a smaller copy of a photo that is checked anyway, with
 * other bytes, so checking it raises the same alert twice. Only a file whose
 * id the index really holds counts (`keys`, checked by the caller): any
 * other file in such a folder is checked, so it is no hiding place.
 */
class SystemThumbnail(path: String) {

    /** The index keys this file would be the thumbnail of; empty when its path isn't a thumbnail's. */
    val keys: Set<String> = keysOf(path)

    private companion object {
        const val FOLDER = ".thumbnails"
        const val SEPARATOR = "/"
        val NAME = Regex("""(\d{1,19})\.(jpg|jpeg|png|webp)""", RegexOption.IGNORE_CASE)
        val COLLECTIONS = listOf("images", "video")

        fun keysOf(path: String): Set<String> {
            val parts = path.split(SEPARATOR)

            if (parts.size < 2 || parts[parts.size - 2] != FOLDER) {
                return emptySet()
            }

            val id = NAME.matchEntire(parts.last())?.groupValues?.get(1) ?: return emptySet()

            return COLLECTIONS.map { "$it${MediaRow.SEPARATOR}$id" }.toSet()
        }
    }
}
