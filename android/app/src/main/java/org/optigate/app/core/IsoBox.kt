package org.optigate.app.core

import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer

/**
 * One ISO base media box (MP4, MOV, 3GP), held in memory: its four-letter
 * kind and its payload (internal #534 step 4c). Only the movie box and what's in
 * it are ever held so; the media data is read from the file a part at a
 * time.
 */
class IsoBox(val kind: String, val payload: ByteArray) {

    init {
        require(kind.length == KIND_BYTES) { "a box's kind is four letters" }
    }

    /** The boxes that fill the payload exactly, from `start`. */
    fun children(start: Int = 0): List<IsoBox> {
        val children = mutableListOf<IsoBox>()
        var at = start

        while (at < payload.size) {
            val header = IsoHeader.parse(payload.copyOfRange(at, minOf(payload.size, at + IsoHeader.MOST_BYTES)), at.toLong(), payload.size.toLong())

            children.add(IsoBox(header.kind, payload.copyOfRange(header.payloadStart.toInt(), header.end.toInt())))
            at = header.end.toInt()
        }

        return children
    }

    /** The whole box, with a short header. */
    fun bytes(): ByteArray {
        val size = IsoHeader.SHORT_BYTES + payload.size

        return ByteBuffer.allocate(size).putInt(size).put(kind.toByteArray(Charsets.ISO_8859_1)).put(payload).array()
    }

    /** A four-byte number at `at` in the payload. */
    fun word(at: Int): Long = if (at + WORD > payload.size) throw NotPlain("a $kind box is cut short") else ByteBuffer.wrap(payload, at, WORD).int.toLong() and WORD_MASK

    companion object {
        const val KIND_BYTES = 4
        const val WORD = 4
        private const val WORD_MASK = (1L shl Integer.SIZE) - 1

        /** A container made of these boxes, in order. */
        fun of(kind: String, children: List<IsoBox>, prefix: ByteArray = ByteArray(0)): IsoBox {
            val payload = ByteArrayOutputStream()

            payload.write(prefix)
            children.forEach { payload.write(it.bytes()) }

            return IsoBox(kind, payload.toByteArray())
        }
    }
}

/** Where one box starts, what it is, and where its payload lies, in a file or a payload `limit` bytes long. */
class IsoHeader private constructor(val kind: String, val payloadStart: Long, val end: Long) {

    val payloadSize: Long = end - payloadStart

    companion object {
        const val SHORT_BYTES = 8
        const val MOST_BYTES = 16
        private const val LARGE = 1L
        private const val WORD_MASK = (1L shl Integer.SIZE) - 1

        /** `head`: at least the first 16 bytes from `start`, or all there are. */
        fun parse(head: ByteArray, start: Long, limit: Long): IsoHeader {
            if (head.size < SHORT_BYTES) {
                throw NotPlain("a box is cut short")
            }

            val buffer = ByteBuffer.wrap(head)
            var size = buffer.getInt(0).toLong() and WORD_MASK
            val kind = String(head, IsoBox.WORD, IsoBox.KIND_BYTES, Charsets.ISO_8859_1)
            var headerBytes = SHORT_BYTES

            if (size == LARGE) {
                if (head.size < MOST_BYTES) {
                    throw NotPlain("a box is cut short")
                }

                size = buffer.getLong(SHORT_BYTES)
                headerBytes = MOST_BYTES
            }

            if (size < headerBytes || start + size > limit) {
                throw NotPlain("a box's size doesn't fit")
            }

            return IsoHeader(kind, start + headerBytes, start + size)
        }
    }
}
