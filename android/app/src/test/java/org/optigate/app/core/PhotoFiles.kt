package org.optigate.app.core

import java.io.ByteArrayOutputStream
import java.util.zip.CRC32
import java.util.zip.Deflater

/** Small made-up photo files, built piece by piece (the same as the box's tests/test_plain_photo.py). */
object PhotoFiles {

    fun bytes(vararg values: Int): ByteArray = ByteArray(values.size) { values[it].toByte() }

    fun ascii(text: String): ByteArray = text.toByteArray(Charsets.ISO_8859_1)

    fun segment(marker: Int, payload: ByteArray): ByteArray =
        bytes(255, marker, (payload.size + 2) / 256, (payload.size + 2) % 256) + payload

    val START = bytes(255, 216)
    val END = bytes(255, 217)
    val TABLES = segment(219, ByteArray(65))
    val FRAME = segment(192, bytes(8, 0, 16, 0, 16, 1, 1, 17, 0))
    val CODES = segment(196, bytes(0, 1) + ByteArray(15) + bytes(5))
    val SCAN = segment(218, bytes(1, 1, 0, 0, 63, 0))
    val PICTURE = bytes(12, 34, 255, 0, 56, 255, 208, 78)
    val ADOBE = segment(238, ascii("Adobe") + ByteArray(7))
    val BODY = TABLES + FRAME + CODES + SCAN + PICTURE + END
    val JPEG = START + BODY

    /** An EXIF segment with one entry, `littleEndian` or not: its orientation. */
    fun exif(orientation: Int, littleEndian: Boolean = true): ByteArray = segment(225, ascii("Exif") + bytes(0, 0) + tiff(orientation, littleEndian))

    fun tiff(orientation: Int, littleEndian: Boolean = true): ByteArray =
        if (littleEndian) {
            ascii("II") + bytes(42, 0, 8, 0, 0, 0, 1, 0, 18, 1, 3, 0, 1, 0, 0, 0, orientation, 0, 0, 0, 0, 0, 0, 0)
        } else {
            ascii("MM") + bytes(0, 42, 0, 0, 0, 8, 0, 1, 1, 18, 0, 3, 0, 0, 0, 1, 0, orientation, 0, 0, 0, 0, 0, 0)
        }

    fun xmp(text: String): ByteArray = segment(225, ascii("http://ns.adobe.com/xap/1.0/") + bytes(0) + ascii(text))

    private fun little(value: Int, size: Int): ByteArray = ByteArray(size) { (value ushr (8 * it)).toByte() }

    private fun block(name: String, data: ByteArray): ByteArray = little(0, 2) + little(2561, 2) + little(name.length, 4) + ascii(name) + data

    /** What Samsung's camera writes after the image's end: named blocks, then the list of them. */
    fun samsungTrailer(vararg blocks: Pair<String, ByteArray>): ByteArray {
        val written = blocks.map { (name, data) -> block(name, data) }
        val body = written.fold(ByteArray(0)) { all, one -> all + one }

        var at = 0
        val entries = written.map { one ->
            val entry = little(0, 2) + little(2561, 2) + little(body.size - at, 4) + little(one.size, 4)

            at += one.size

            entry
        }

        val list = ascii("SEFH") + little(107, 4) + little(blocks.size, 4) + entries.fold(ByteArray(0)) { all, one -> all + one }

        return body + list + little(list.size, 4) + ascii("SEFT")
    }

    val CAMERA_TAGS = samsungTrailer(
        "Image_UTC_Data" to ascii("1795800000000"), "MCC_Data" to ascii("310"), "Camera_Capture_Mode_Info" to ascii("1"),
    )

    fun word(value: Int): ByteArray = bytes(value ushr 24, value ushr 16, value ushr 8, value)

    fun chunk(kind: String, payload: ByteArray): ByteArray {
        val crc = CRC32().apply {
            update(ascii(kind))
            update(payload)
        }

        return word(payload.size) + ascii(kind) + payload + word(crc.value.toInt())
    }

    val SIGNATURE = bytes(137, 80, 78, 71, 13, 10, 26, 10)
    val HEADER = chunk("IHDR", word(16) + word(16) + bytes(8, 0, 0, 0, 0))
    val PIXELS = chunk("IDAT", deflated(ByteArray(17 * 16)))
    val FINISH = chunk("IEND", ByteArray(0))
    val PNG = SIGNATURE + HEADER + PIXELS + FINISH

    private fun deflated(bytes: ByteArray): ByteArray {
        val deflater = Deflater().apply {
            setInput(bytes)
            finish()
        }

        val out = ByteArrayOutputStream()
        val buffer = ByteArray(1024)

        while (!deflater.finished()) {
            out.write(buffer, 0, deflater.deflate(buffer))
        }

        return out.toByteArray()
    }
}
