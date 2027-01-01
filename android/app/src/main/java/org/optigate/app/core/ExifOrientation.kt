package org.optigate.app.core

import java.nio.BufferUnderflowException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** The one thing read from a photo's EXIF before it is removed: its orientation, from the first directory. */
class ExifOrientation(private val tiff: ByteArray) {

    /** Null when the EXIF has none, or can't be read. */
    fun read(): PhotoOrientation? {
        val order = when {
            tiff.startsWith(LITTLE) -> ByteOrder.LITTLE_ENDIAN
            tiff.startsWith(BIG) -> ByteOrder.BIG_ENDIAN
            else -> return null
        }

        return try {
            firstDirectory(ByteBuffer.wrap(tiff).order(order))
        } catch (e: BufferUnderflowException) {
            null
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    private fun firstDirectory(buffer: ByteBuffer): PhotoOrientation? {
        buffer.position(DIRECTORY_AT)
        buffer.position(buffer.int)

        repeat(buffer.short.toInt()) {
            val tag = buffer.short.toInt()
            val type = buffer.short.toInt()
            val count = buffer.int
            val value = buffer.short.toInt()

            buffer.short

            if (tag == ORIENTATION && type == SHORT && count == 1) {
                return PhotoOrientation.of(value)
            }
        }

        return null
    }

    private fun ByteArray.startsWith(text: String): Boolean =
        size >= text.length && text.indices.all { this[it].toInt() == text[it].code }

    private companion object {
        const val LITTLE = "II"
        const val BIG = "MM"
        const val DIRECTORY_AT = 4
        const val ORIENTATION = 274
        const val SHORT = 3
    }
}
