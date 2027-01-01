package org.optigate.app.core

/**
 * What a file is, from its first bytes (internal #534, design note 4.2 #5): a
 * hidden folder's files are listed by name, and only an image or video
 * counts. Never the name or extension.
 */
class FileHead(private val bytes: ByteArray) {

    enum class Kind { IMAGE, VIDEO, OTHER }

    val kind: Kind = when {
        starts(JPEG) || starts(PNG) || ascii(0, GIF) || (ascii(0, RIFF) && ascii(WEBP_AT, WEBP)) -> Kind.IMAGE
        ascii(BOX_TYPE_AT, FTYP) && brand() in IMAGE_BRANDS -> Kind.IMAGE
        ascii(BOX_TYPE_AT, FTYP) -> Kind.VIDEO
        starts(MATROSKA) -> Kind.VIDEO
        else -> Kind.OTHER
    }

    private fun starts(prefix: IntArray): Boolean =
        bytes.size >= prefix.size && prefix.indices.all { (bytes[it].toInt() and BYTE_MASK) == prefix[it] }

    private fun ascii(at: Int, text: String): Boolean =
        bytes.size >= at + text.length && text.indices.all { bytes[at + it].toInt() == text[it].code }

    private fun brand(): String =
        if (bytes.size >= BRAND_AT + BRAND_LENGTH) String(bytes, BRAND_AT, BRAND_LENGTH, Charsets.US_ASCII) else ""

    companion object {
        /** Enough for every signature below. */
        const val LENGTH = 16

        private const val BYTE_MASK = 255

        /** JPEG's start-of-image marker, then a segment marker. */
        private val JPEG = intArrayOf(255, 216, 255)

        /** PNG's signature: 137, then "PNG". */
        private val PNG = intArrayOf(137, 80, 78, 71)

        private const val GIF = "GIF8"
        private const val RIFF = "RIFF"
        private const val WEBP = "WEBP"
        private const val WEBP_AT = 8

        /** ISO media files (MP4, 3GP, HEIF, AVIF): a box size, then "ftyp" and the major brand. */
        private const val FTYP = "ftyp"
        private const val BOX_TYPE_AT = 4
        private const val BRAND_AT = 8
        private const val BRAND_LENGTH = 4
        private val IMAGE_BRANDS = setOf("heic", "heix", "heim", "heis", "mif1", "msf1", "avif", "avis")

        /** Matroska and WebM: the EBML header. */
        private val MATROSKA = intArrayOf(26, 69, 223, 163)
    }
}
