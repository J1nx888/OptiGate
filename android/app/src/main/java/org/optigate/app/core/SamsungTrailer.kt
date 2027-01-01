package org.optigate.app.core

import java.nio.BufferUnderflowException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The tags Samsung's camera and screenshots write after the image's end
 * (internal #534, design note 4.7; owner, 2026-11-28): left out like EXIF, when
 * they are only that. Every byte belongs to a listed block or to the list
 * (read from Test-S23's files: blocks, "SEFH", the list, its length,
 * "SEFT"), it is small, and no block holds a video or a picture.
 */
class SamsungTrailer(private val bytes: ByteArray) {

    fun onlyTags(): Boolean =
        bytes.size <= MAX_BYTES && PICTURE_OR_VIDEO.none { it in text() } &&
            try {
                everyByteIsListed()
            } catch (e: BufferUnderflowException) {
                false
            } catch (e: IllegalArgumentException) {
                false
            }

    private fun everyByteIsListed(): Boolean {
        val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)

        buffer.position(bytes.size - END.length - Int.SIZE_BYTES)

        val listBytes = buffer.int

        if (word(buffer) != END) {
            return false
        }

        val list = bytes.size - END.length - Int.SIZE_BYTES - listBytes

        buffer.position(list)

        if (word(buffer) != LIST) {
            return false
        }

        buffer.int

        val count = buffer.int

        if (count !in 1..MAX_BLOCKS || listBytes != LIST_FIXED + count * ENTRY_BYTES) {
            return false
        }

        val blocks = List(count) { block(buffer, list) }

        return blocks.sortedBy { it.first }.fold(0) { at, block -> if (block.first == at) block.last + 1 else NOWHERE } == list
    }

    /** Where one listed block is; an offset counts back from the list. */
    private fun block(buffer: ByteBuffer, list: Int): IntRange {
        buffer.int

        val offset = buffer.int
        val length = buffer.int

        require(offset in 1..list && length in 1..offset) { "a block outside the trailer" }

        return list - offset until list - offset + length
    }

    private fun word(buffer: ByteBuffer): String {
        val word = ByteArray(Int.SIZE_BYTES)

        buffer.get(word)

        return String(word, Charsets.ISO_8859_1)
    }

    private fun text(): String = String(bytes, Charsets.ISO_8859_1)

    private companion object {
        const val MAX_BYTES = 64 * 1024
        const val MAX_BLOCKS = 64
        const val LIST = "SEFH"
        const val END = "SEFT"
        const val LIST_FIXED = 12
        const val ENTRY_BYTES = 12
        const val NOWHERE = -1

        /** How a video, a JPEG, a PNG, a WebP, a GIF or Samsung's motion photo begins. */
        val PICTURE_OR_VIDEO = listOf(
            "ftyp", "moov", String(JpegStripper.START, Charsets.ISO_8859_1) + String(byteArrayOf(-1), Charsets.ISO_8859_1),
            "PNG", "WEBP", "GIF8", "Motion",
        )
    }
}
