package org.optigate.app.core

import java.io.ByteArrayOutputStream
import java.util.zip.CRC32

/**
 * One PNG image without its metadata (internal #534, design note 4.7): its
 * header, palette, transparency and pixel data, copied unchanged. The
 * known descriptive chunks are left out; an animation, anything after the
 * image's end and any other chunk make it not plain. The same list as the
 * box's (dashboard/services/plain_photo.py). Used once.
 */
class PngStripper(private val bytes: ByteArray) {

    private val walk = ByteWalk(bytes)

    private val kept = ByteArrayOutputStream(bytes.size)

    private val kinds = mutableListOf<String>()

    private var orientation: PhotoOrientation? = null

    fun strip(): PlainPhoto {
        kept.write(walk.take(START.size.toLong()))

        while (END !in kinds) {
            chunk()
        }

        if (!walk.atEnd) {
            throw NotPlain("something follows the image's end")
        }

        if (DATA !in kinds) {
            throw NotPlain("no picture")
        }

        return PlainPhoto(kept.toByteArray(), orientation ?: PhotoOrientation.UPRIGHT)
    }

    private fun chunk() {
        val from = walk.at
        val length = walk.word()
        val kind = String(walk.take(WORD_BYTES), Charsets.ISO_8859_1)
        val payload = walk.take(length)

        checksum(kind, payload, walk.word())

        if (kind in LEFT_OUT && kinds.isNotEmpty()) {
            if (kind == EXIF && orientation == null) {
                orientation = ExifOrientation(payload).read()
            }

            return
        }

        inOrder(kind)
        size(kind, payload)

        kinds.add(kind)
        kept.write(bytes, from, walk.at - from)
    }

    private fun checksum(kind: String, payload: ByteArray, expected: Long) {
        val crc = CRC32()

        crc.update(kind.toByteArray(Charsets.ISO_8859_1))
        crc.update(payload)

        if (crc.value != expected) {
            throw NotPlain("a chunk's checksum is wrong")
        }
    }

    private fun inOrder(kind: String) {
        val place = ORDER.indexOf(kind)
        val last = if (kinds.isEmpty()) BEFORE_FIRST else ORDER.indexOf(kinds.last())

        if (kinds.isEmpty() && kind != HEADER) {
            throw NotPlain("no header")
        }

        if (place < last || (place == last && kind != DATA)) {
            throw NotPlain("a chunk unknown, out of order or repeated")
        }
    }

    private fun size(kind: String, payload: ByteArray) {
        if (kind == END && payload.isNotEmpty()) {
            throw NotPlain("the end holds data")
        }

        if (kind == HEADER) {
            val fields = ByteWalk(payload)

            if (payload.size != HEADER_BYTES || fields.word() == 0L || fields.word() == 0L) {
                throw NotPlain("a header with no size")
            }
        }
    }

    companion object {
        val START = byteArrayOf(137.toByte(), 80, 78, 71, 13, 10, 26, 10)

        private const val HEADER = "IHDR"
        private const val DATA = "IDAT"
        private const val END = "IEND"
        private val ORDER = listOf(HEADER, "PLTE", "tRNS", DATA, END)
        private const val BEFORE_FIRST = -1
        private const val HEADER_BYTES = 13
        private const val WORD_BYTES = 4L

        private const val EXIF = "eXIf"

        /** PNG's own descriptive chunks: colour, size, time, text and EXIF. */
        private val LEFT_OUT = setOf(
            EXIF, "tEXt", "zTXt", "iTXt", "tIME", "pHYs", "gAMA", "cHRM", "sRGB", "iCCP", "cICP", "sBIT", "bKGD", "hIST",
            "sPLT",
        )
    }
}
