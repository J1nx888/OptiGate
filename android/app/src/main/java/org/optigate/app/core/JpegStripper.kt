package org.optigate.app.core

import java.io.ByteArrayOutputStream

/**
 * One JPEG image without its metadata (internal #534, design note 4.7): its
 * frame, tables, scans and Adobe's colour marker, copied unchanged. The
 * application segments, comments and Samsung's tags after the image's end
 * (SamsungTrailer) are left out; a second image, motion or depth data,
 * anything else after the end and anything the walk doesn't know make it
 * not plain. What is kept is the same list as the box's
 * (dashboard/services/plain_photo.py). Used once.
 */
class JpegStripper(private val bytes: ByteArray) {

    private val walk = ByteWalk(bytes)

    private val kept = ByteArrayOutputStream(bytes.size)

    private var orientation: PhotoOrientation? = null

    private var frames = 0

    private var scans = 0

    fun strip(): PlainPhoto {
        kept.write(walk.take(START.size.toLong()))

        while (true) {
            val from = walk.at
            val marker = marker()

            if (marker == END) {
                kept.write(bytes, from, walk.at - from)
                break
            }

            val payload = payload()

            if (keeps(marker, payload)) {
                kept.write(bytes, from, walk.at - from)
            }

            if (marker == SCAN) {
                copyScan()
            }
        }

        if (!walk.atEnd && !SamsungTrailer(bytes.copyOfRange(walk.at, bytes.size)).onlyTags()) {
            throw NotPlain("something follows the image's end")
        }

        if (frames != 1 || scans == 0) {
            throw NotPlain("not exactly one image")
        }

        return PlainPhoto(kept.toByteArray(), orientation ?: PhotoOrientation.UPRIGHT)
    }

    private fun marker(): Int {
        if (walk.byte() != MARK) {
            throw NotPlain("a segment doesn't start with its marker")
        }

        return walk.byte()
    }

    private fun payload(): ByteArray = walk.take((walk.short() - LENGTH_BYTES).toLong())

    private fun keeps(marker: Int, payload: ByteArray): Boolean {
        when (marker) {
            in FRAMES -> frame(payload)
            SCAN -> scan(payload)
            QUANTIZATION -> quantization(payload)
            HUFFMAN -> huffman(payload)
            RESTART_INTERVAL -> exactly(payload, INTERVAL_BYTES)
            ADOBE -> return adobe(payload)
            EXIF_OR_XMP -> return exifOrXmp(payload)
            MULTI_PICTURE -> return multiPicture(payload)
            in APPLICATION, COMMENT -> return false
            else -> throw NotPlain("a segment of type $marker isn't part of a plain photo")
        }

        return true
    }

    private fun frame(payload: ByteArray) {
        frames += 1

        val fields = ByteWalk(payload)

        fields.byte()

        val height = fields.short()
        val width = fields.short()
        val components = fields.byte()

        if (height == 0 || width == 0 || components !in COMPONENTS) {
            throw NotPlain("a frame with no size or unknown components")
        }

        exactly(payload, fields.at + FRAME_PER_COMPONENT * components)
    }

    private fun scan(payload: ByteArray) {
        scans += 1

        val components = ByteWalk(payload).byte()

        if (components !in 1..MOST_SCANNED) {
            throw NotPlain("a scan with no components")
        }

        exactly(payload, SCAN_FIXED + SCAN_PER_COMPONENT * components)
    }

    private fun quantization(payload: ByteArray) {
        val tables = ByteWalk(payload)

        while (!tables.atEnd) {
            val kind = tables.byte()
            val precision = kind / NIBBLE

            if (precision > 1 || kind % NIBBLE >= TABLE_IDS) {
                throw NotPlain("an unknown quantization table")
            }

            tables.take(TABLE_VALUES * (precision + 1L))
        }

        exactly(payload, tables.at)
    }

    private fun huffman(payload: ByteArray) {
        val tables = ByteWalk(payload)

        while (!tables.atEnd) {
            val kind = tables.byte()
            val codes = (1..CODE_LENGTHS).sumOf { tables.byte() }

            if (kind / NIBBLE > 1 || kind % NIBBLE >= TABLE_IDS || codes > MOST_CODES) {
                throw NotPlain("an unknown Huffman table")
            }

            tables.take(codes.toLong())
        }

        exactly(payload, tables.at)
    }

    /** Without it the colours would be wrong, so a longer one isn't just left out. */
    private fun adobe(payload: ByteArray): Boolean {
        if (!ByteWalk(payload).startsWith(ADOBE_NAME)) {
            return false
        }

        exactly(payload, ADOBE_BYTES)

        return true
    }

    private fun exifOrXmp(payload: ByteArray): Boolean {
        val segment = ByteWalk(payload)

        if (segment.startsWith(EXIF) && orientation == null) {
            orientation = ExifOrientation(payload.copyOfRange(EXIF.size, payload.size)).read()
        }

        if (segment.startsWith(XMP)) {
            val text = String(payload, Charsets.ISO_8859_1)

            if (MORE_THAN_A_PHOTO.any { it in text }) {
                throw NotPlain("motion or depth data")
            }
        }

        return false
    }

    private fun multiPicture(payload: ByteArray): Boolean {
        if (ByteWalk(payload).startsWith(MPF)) {
            throw NotPlain("several pictures")
        }

        return false
    }

    private fun exactly(payload: ByteArray, length: Int) {
        if (payload.isEmpty() || payload.size != length) {
            throw NotPlain("a segment longer or shorter than what it holds")
        }
    }

    /** The compressed picture: up to the next marker that isn't a restart. */
    private fun copyScan() {
        val from = walk.at

        while (true) {
            if (walk.byte() != MARK) {
                continue
            }

            val following = walk.byte()

            if (following != STUFFED && following !in RESTARTS) {
                break
            }
        }

        walk.back(LENGTH_BYTES)
        kept.write(bytes, from, walk.at - from)
    }

    companion object {
        val START = byteArrayOf(255.toByte(), 216.toByte())

        private const val MARK = 255
        private const val STUFFED = 0
        private const val END = 217
        private val FRAMES = 192..194
        private const val HUFFMAN = 196
        private val RESTARTS = 208..215
        private const val SCAN = 218
        private const val QUANTIZATION = 219
        private const val RESTART_INTERVAL = 221
        private const val EXIF_OR_XMP = 225
        private const val MULTI_PICTURE = 226
        private const val ADOBE = 238
        private val APPLICATION = 224..239
        private const val COMMENT = 254

        private const val LENGTH_BYTES = 2
        private const val INTERVAL_BYTES = 2

        /** Grey or colour. Four (CMYK) can look different in a browser, and no phone's camera makes it. */
        private val COMPONENTS = setOf(1, 3)
        private const val MOST_SCANNED = 4
        private const val FRAME_PER_COMPONENT = 3
        private const val SCAN_FIXED = 4
        private const val SCAN_PER_COMPONENT = 2
        private const val NIBBLE = 16
        private const val TABLE_IDS = 4
        private const val TABLE_VALUES = 64
        private const val CODE_LENGTHS = 16
        private const val MOST_CODES = 256
        private const val ADOBE_BYTES = 12

        private val ADOBE_NAME = "Adobe".toByteArray()
        private val EXIF = "Exif".toByteArray() + ByteArray(2)
        private val XMP = "http://ns.adobe.com/x".toByteArray()
        private val MPF = "MPF".toByteArray() + ByteArray(1)

        /** What XMP calls a video, a depth map, a gain map or another picture kept with the photo. */
        private val MORE_THAN_A_PHOTO = listOf(
            "MotionPhoto", "MicroVideo", "GDepth", "GImage", "GContainer", "Container:Directory", "hdrgm",
        )
    }
}
