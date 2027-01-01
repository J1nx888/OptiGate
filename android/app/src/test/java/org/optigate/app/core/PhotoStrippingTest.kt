package org.optigate.app.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.PhotoFiles.ADOBE
import org.optigate.app.core.PhotoFiles.BODY
import org.optigate.app.core.PhotoFiles.CAMERA_TAGS
import org.optigate.app.core.PhotoFiles.CODES
import org.optigate.app.core.PhotoFiles.END
import org.optigate.app.core.PhotoFiles.FINISH
import org.optigate.app.core.PhotoFiles.FRAME
import org.optigate.app.core.PhotoFiles.HEADER
import org.optigate.app.core.PhotoFiles.JPEG
import org.optigate.app.core.PhotoFiles.PICTURE
import org.optigate.app.core.PhotoFiles.PIXELS
import org.optigate.app.core.PhotoFiles.PNG
import org.optigate.app.core.PhotoFiles.SCAN
import org.optigate.app.core.PhotoFiles.SIGNATURE
import org.optigate.app.core.PhotoFiles.START
import org.optigate.app.core.PhotoFiles.TABLES
import org.optigate.app.core.PhotoFiles.ascii
import org.optigate.app.core.PhotoFiles.bytes
import org.optigate.app.core.PhotoFiles.chunk
import org.optigate.app.core.PhotoFiles.exif
import org.optigate.app.core.PhotoFiles.samsungTrailer
import org.optigate.app.core.PhotoFiles.segment
import org.optigate.app.core.PhotoFiles.tiff
import org.optigate.app.core.PhotoFiles.word
import org.optigate.app.core.PhotoFiles.xmp

/** Removing a photo's metadata, and what isn't a plain photo (internal #534, design note 4.7). */
class PhotoStrippingTest {

    private fun jpeg(file: ByteArray): PlainPhoto = JpegStripper(file).strip()

    private fun png(file: ByteArray): PlainPhoto = PngStripper(file).strip()

    private fun notPlain(strip: () -> PlainPhoto) {
        assertThrows(NotPlain::class.java) { strip() }
    }

    @Test
    fun aPlainJpegIsCopiedUnchanged() {
        assertArrayEquals(JPEG, jpeg(JPEG).bytes)
        assertEquals(PhotoOrientation.UPRIGHT, jpeg(JPEG).orientation)
    }

    @Test
    fun aJpegsMetadataIsLeftOutWhereverItSits() {
        val described = listOf(
            segment(224, ascii("JFIF") + ByteArray(10)),
            exif(1),
            xmp("<x:xmpmeta/>"),
            segment(226, ascii("ICC_PROFILE") + ByteArray(20)),
            segment(237, ascii("Photoshop 3.0")),
            segment(239, ascii("anything")),
            segment(238, ascii("something else")),
            segment(254, ascii("a comment")),
        )

        described.forEach { extra ->
            assertArrayEquals(JPEG, jpeg(START + extra + BODY).bytes)
            assertArrayEquals(JPEG, jpeg(START + TABLES + extra + FRAME + CODES + SCAN + PICTURE + END).bytes)
            assertArrayEquals(
                START + TABLES + FRAME + CODES + SCAN + PICTURE + SCAN + PICTURE + END,
                jpeg(START + TABLES + FRAME + CODES + SCAN + PICTURE + extra + SCAN + PICTURE + END).bytes,
            )
        }
    }

    @Test
    fun whatIsLeftOutIsNowhereInWhatIsSent() {
        val marker = ascii("WHERE-IT-WAS-TAKEN")

        val sent = jpeg(START + segment(225, ascii("Exif") + ByteArray(2) + marker) + segment(254, marker) + BODY).bytes

        assertTrue(String(marker, Charsets.ISO_8859_1) !in String(sent, Charsets.ISO_8859_1))
    }

    @Test
    fun theAdobeColourMarkerIsKept() {
        assertArrayEquals(START + ADOBE + BODY, jpeg(START + ADOBE + BODY).bytes)
    }

    @Test
    fun progressiveAndRestartIntervalsAreKept() {
        val frame = segment(194, bytes(8, 0, 16, 0, 16, 3, 1, 17, 0, 2, 17, 0, 3, 17, 0))
        val interval = segment(221, bytes(0, 4))
        val file = START + TABLES + interval + frame + CODES + SCAN + PICTURE + CODES + SCAN + PICTURE + END

        assertArrayEquals(file, jpeg(file).bytes)
    }

    @Test
    fun a16BitQuantizationTableAndSeveralInOneSegmentAreKept() {
        val file = START + segment(219, bytes(16) + ByteArray(128) + bytes(1) + ByteArray(64)) + FRAME + CODES + SCAN + PICTURE + END

        assertArrayEquals(file, jpeg(file).bytes)
    }

    @Test
    fun strippingAgainChangesNothing() {
        val once = jpeg(START + exif(6) + BODY).bytes

        assertArrayEquals(once, jpeg(once).bytes)
    }

    @Test
    fun theOrientationComesFromTheExif() {
        PhotoOrientation.entries.forEach { orientation ->
            assertEquals(orientation, jpeg(START + exif(orientation.exif) + BODY).orientation)
            assertEquals(orientation, jpeg(START + exif(orientation.exif, littleEndian = false) + BODY).orientation)
        }

        assertEquals(PhotoOrientation.QUARTER, jpeg(START + exif(6) + exif(3) + BODY).orientation)
    }

    @Test
    fun anotherExifEntryIsntTheOrientation() {
        val entry = { tag: Int, type: Int, value: Int -> bytes(tag % 256, tag / 256, type, 0, 1, 0, 0, 0, value, 0, 0, 0) }
        val start = ascii("II") + bytes(42, 0, 8, 0, 0, 0)

        assertEquals(PhotoOrientation.QUARTER, ExifOrientation(start + bytes(2, 0) + entry(259, 3, 3) + entry(274, 3, 6)).read())
        assertEquals(null, ExifOrientation(start + bytes(1, 0) + entry(259, 3, 6)).read())
        assertEquals(null, ExifOrientation(start + bytes(1, 0) + entry(274, 4, 6)).read())
        assertEquals(null, ExifOrientation(start + bytes(0, 0)).read())
    }

    @Test
    fun exifThatCantBeReadIsUpright() {
        listOf(0, 9, 255).forEach { assertEquals(PhotoOrientation.UPRIGHT, jpeg(START + exif(it) + BODY).orientation) }

        val whole = tiff(6)

        (0 until whole.size - 6).forEach { length ->
            val cut = segment(225, ascii("Exif") + ByteArray(2) + whole.copyOf(length))

            assertEquals("$length bytes", PhotoOrientation.UPRIGHT, jpeg(START + cut + BODY).orientation)
        }

        val farAway = ascii("II") + bytes(42, 0, 255, 255, 255, 127)

        assertEquals(null, ExifOrientation(farAway).read())
    }

    @Test
    fun theEightOrientationsAreExifs() {
        // Where the stored picture's first row and first column are seen, from the EXIF specification.
        val seen = mapOf(
            1 to ("top" to "left"), 2 to ("top" to "right"), 3 to ("bottom" to "right"), 4 to ("bottom" to "left"),
            5 to ("left" to "top"), 6 to ("right" to "top"), 7 to ("right" to "bottom"), 8 to ("left" to "bottom"),
        )

        seen.forEach { (exif, sides) ->
            val orientation = PhotoOrientation.of(exif)

            assertEquals("$exif", sides, side(orientation, 0, -1) to side(orientation, -1, 0))
        }
    }

    /** Where a side of the picture goes: turned clockwise (y points down), then mirrored left to right. */
    private fun side(orientation: PhotoOrientation, x: Int, y: Int): String {
        var at = x to y

        repeat(orientation.degrees / 90) { at = -at.second to at.first }

        if (orientation.mirrored) {
            at = -at.first to at.second
        }

        return mapOf((0 to -1) to "top", (0 to 1) to "bottom", (-1 to 0) to "left", (1 to 0) to "right").getValue(at)
    }

    @Test
    fun aJpegThatHoldsMoreThanOnePlainPhotoIsRefused() {
        val refused = mapOf(
            "something after its end" to JPEG + bytes(0),
            "a second image after it" to JPEG + JPEG,
            "a video after it" to JPEG + ascii("....ftypisom"),
            "a Multi-Picture index" to START + segment(226, ascii("MPF") + ByteArray(20)) + BODY,
            "a motion photo" to START + xmp("GCamera:MotionPhoto=\"1\"") + BODY,
            "a depth map" to START + xmp("xmlns:GDepth=") + BODY,
            "a gain map" to START + xmp("hdrgm:Version=\"1.0\"") + BODY,
            "two frames" to START + TABLES + FRAME + FRAME + CODES + SCAN + PICTURE + END,
            "no frame" to START + TABLES + CODES + SCAN + PICTURE + END,
            "no scan" to START + TABLES + FRAME + CODES + END,
        )

        refused.forEach { (what, file) ->
            assertThrows(what, NotPlain::class.java) { jpeg(file) }
        }
    }

    @Test
    fun samsungsTagsAfterTheImageAreLeftOut() {
        val camera = jpeg(START + exif(6) + BODY + CAMERA_TAGS)

        assertArrayEquals(JPEG, camera.bytes)
        assertEquals(PhotoOrientation.QUARTER, camera.orientation)

        val screenshot = samsungTrailer("Samsung_Capture_Info" to ascii("Screenshot"), "Captured_App_Info" to ByteArray(68) { 65 })

        assertArrayEquals(JPEG, jpeg(JPEG + screenshot).bytes)
        assertArrayEquals(JPEG, jpeg(JPEG + samsungTrailer("A" to ByteArray(0))).bytes)
    }

    @Test
    fun aTrailerThatHoldsAVideoOrAPictureIsRefused() {
        listOf(
            bytes(0, 0, 0, 24) + ascii("ftypmp42"), ascii("moov"), bytes(255, 216, 255, 224), bytes(137) + ascii("PNG"),
            ascii("RIFF....WEBP"), ascii("GIF89a"),
        ).forEach { hidden ->
            notPlain { jpeg(JPEG + samsungTrailer("Image_UTC_Data" to ByteArray(5) + hidden + ByteArray(5))) }
        }

        notPlain { jpeg(JPEG + samsungTrailer("MotionPhoto_Data" to ByteArray(9))) }
    }

    @Test
    fun aTrailerOverItsSizeIsRefused() {
        val fixed = samsungTrailer("A" to ByteArray(0)).size
        val largest = 64 * 1024 - fixed

        assertArrayEquals(JPEG, jpeg(JPEG + samsungTrailer("A" to ByteArray(largest))).bytes)
        notPlain { jpeg(JPEG + samsungTrailer("A" to ByteArray(largest + 1))) }

        val many = Array(64) { "A" to ByteArray(1) }

        assertArrayEquals(JPEG, jpeg(JPEG + samsungTrailer(*many)).bytes)
        notPlain { jpeg(JPEG + samsungTrailer(*many, "A" to ByteArray(1))) }
    }

    @Test
    fun aTrailerWithAByteThatIsntListedIsRefused() {
        val tags = CAMERA_TAGS
        val at = tags.size - 8 - (12 + 3 * 12)
        val blocks = tags.copyOf(at)
        val list = tags.copyOfRange(at, tags.size)

        listOf(
            bytes(0) + tags,
            blocks + bytes(0) + list,
            tags + bytes(0),
            tags + tags,
            tags + JPEG,
            list,
            blocks,
            list.copyOfRange(list.size - 8, list.size),
            ascii("SEFT"),
            ascii("SEFHSEFT"),
        ).forEachIndexed { index, after ->
            assertThrows("$index", NotPlain::class.java) { jpeg(JPEG + after) }
        }

        (0 until tags.size).forEach { length -> if (length > 0) notPlain { jpeg(JPEG + tags.copyOf(length)) } }
    }

    @Test
    fun aTrailersListMustBeRight() {
        val at = CAMERA_TAGS.size - 8 - (12 + 3 * 12)
        val changed = { offset: Int, value: Int -> CAMERA_TAGS.copyOf().also { it[offset] = value.toByte() } }

        // Its mark, its count, each entry's offset and length, its own length and the end's mark.
        val fields = listOf(at, at + 8) + (0 until 3).flatMap { listOf(at + 12 + 12 * it + 4, at + 12 + 12 * it + 8) } +
            listOf(CAMERA_TAGS.size - 8, CAMERA_TAGS.size - 4)

        fields.forEach { field ->
            listOf(0, 1, CAMERA_TAGS[field] + 1, CAMERA_TAGS[field] - 1, 255).map { it.toByte() }.filter { it != CAMERA_TAGS[field] }.forEach { value ->
                assertThrows("$field $value", NotPlain::class.java) { jpeg(JPEG + changed(field, value.toInt())) }
            }
        }
    }

    @Test
    fun aListThatCountsABlockTwiceIsRefused() {
        val one = samsungTrailer("A" to ByteArray(4))
        val two = samsungTrailer("A" to ByteArray(4), "A" to ByteArray(4))
        val list = two.size - 8 - (12 + 2 * 12)
        val twice = two.copyOf()

        // The second entry names the first block again; the second block isn't listed.
        two.copyInto(twice, list + 24, list + 12, list + 24)

        notPlain { jpeg(JPEG + twice) }
        assertArrayEquals(JPEG, jpeg(JPEG + one).bytes)
        assertArrayEquals(JPEG, jpeg(JPEG + two).bytes)
    }

    @Test
    fun theListMayNameTheBlocksInAnyOrder() {
        val two = samsungTrailer("A" to ByteArray(4), "B" to ByteArray(9))
        val list = two.size - 8 - (12 + 2 * 12)
        val swapped = two.copyOf()

        two.copyInto(swapped, list + 12, list + 24, list + 36)
        two.copyInto(swapped, list + 24, list + 12, list + 24)

        assertArrayEquals(JPEG, jpeg(JPEG + swapped).bytes)
    }

    @Test
    fun aListLongerThanItsEntriesIsRefused() {
        val one = samsungTrailer("A" to ByteArray(4))
        val end = one.size - 8
        val longer = one.copyOf(end) + ByteArray(12) + bytes(12 + 2 * 12, 0, 0, 0) + ascii("SEFT")

        notPlain { jpeg(JPEG + longer) }
    }

    @Test
    fun aPngHasNoSuchTags() {
        notPlain { png(PNG + CAMERA_TAGS) }
    }

    @Test
    fun aJpegTheWalkDoesntKnowIsRefused() {
        listOf(193 + 2, 197, 201, 204, 216, 220, 222, 223, 240, 253, 1).forEach { marker ->
            notPlain { jpeg(START + segment(marker, bytes(0, 0)) + BODY) }
        }

        listOf(
            START + bytes(0) + BODY,
            START + segment(219, ByteArray(66)) + BODY,
            START + segment(219, bytes(32) + ByteArray(64)) + BODY,
            START + segment(219, bytes(32) + ByteArray(192)) + BODY,
            START + segment(219, bytes(4) + ByteArray(64)) + BODY,
            START + segment(219, ByteArray(0)) + BODY,
            START + segment(196, bytes(0, 1) + ByteArray(15) + bytes(5, 5)) + BODY,
            START + segment(196, bytes(32, 1) + ByteArray(15) + bytes(5)) + BODY,
            START + segment(196, bytes(0) + ByteArray(16) { 255.toByte() } + ByteArray(16 * 255)) + BODY,
            START + segment(221, bytes(0, 4, 0)) + BODY,
            START + segment(238, ascii("Adobe") + ByteArray(8)) + BODY,
            START + TABLES + segment(192, bytes(8, 0, 0, 0, 16, 1, 1, 17, 0)) + CODES + SCAN + PICTURE + END,
            START + TABLES + segment(192, bytes(8, 0, 16, 0, 16, 2, 1, 17, 0, 2, 17, 0)) + CODES + SCAN + PICTURE + END,
            START + TABLES + segment(192, bytes(8, 0, 16, 0, 16, 4, 1, 17, 0, 2, 17, 0, 3, 17, 0, 4, 17, 0)) + CODES + SCAN + PICTURE + END,
            START + TABLES + segment(192, bytes(8, 0, 16, 0, 16, 1, 1, 17, 0, 9)) + CODES + SCAN + PICTURE + END,
            START + TABLES + FRAME + CODES + segment(218, bytes(0, 1, 0, 0, 63, 0)) + PICTURE + END,
            START + TABLES + FRAME + CODES + segment(218, bytes(1, 1, 0, 0, 63, 0, 9)) + PICTURE + END,
            START + bytes(255, 254, 0, 1) + BODY,
        ).forEachIndexed { index, file ->
            assertThrows("$index", NotPlain::class.java) { jpeg(file) }
        }
    }

    @Test
    fun aJpegCutShortAnywhereIsRefused() {
        (2 until JPEG.size).forEach { length -> notPlain { jpeg(JPEG.copyOf(length)) } }
    }

    @Test
    fun aPlainPngIsCopiedUnchanged() {
        assertArrayEquals(PNG, png(PNG).bytes)

        val palette = SIGNATURE + HEADER + chunk("PLTE", ByteArray(3)) + chunk("tRNS", ByteArray(1)) + PIXELS + PIXELS + FINISH

        assertArrayEquals(palette, png(palette).bytes)
    }

    @Test
    fun aPngsMetadataIsLeftOutWhereverItSits() {
        listOf("tEXt", "zTXt", "iTXt", "tIME", "pHYs", "gAMA", "cHRM", "sRGB", "iCCP", "sBIT", "bKGD", "eXIf").forEach { kind ->
            val extra = chunk(kind, ascii("described"))

            assertArrayEquals(kind, PNG, png(SIGNATURE + HEADER + extra + PIXELS + FINISH).bytes)
            assertArrayEquals(kind, PNG, png(SIGNATURE + HEADER + PIXELS + extra + FINISH).bytes)
        }

        assertEquals(PhotoOrientation.QUARTER, png(SIGNATURE + HEADER + chunk("eXIf", tiff(6)) + PIXELS + FINISH).orientation)
    }

    @Test
    fun aPngThatHoldsMoreOrIsUnknownIsRefused() {
        val refused = mapOf(
            "something after its end" to PNG + bytes(0),
            "a second image" to PNG + PNG,
            "an animation" to SIGNATURE + HEADER + chunk("acTL", word(1) + word(0)) + PIXELS + FINISH,
            "a frame" to SIGNATURE + HEADER + PIXELS + chunk("fdAT", ByteArray(8)) + FINISH,
            "an unknown chunk" to SIGNATURE + HEADER + chunk("caBX", ByteArray(8)) + PIXELS + FINISH,
            "no header" to SIGNATURE + PIXELS + FINISH,
            "text before the header" to SIGNATURE + chunk("tEXt", ascii("a")) + HEADER + PIXELS + FINISH,
            "two headers" to SIGNATURE + HEADER + HEADER + PIXELS + FINISH,
            "no picture" to SIGNATURE + HEADER + FINISH,
            "a palette after the picture" to SIGNATURE + HEADER + PIXELS + chunk("PLTE", ByteArray(3)) + FINISH,
            "data in its end" to SIGNATURE + HEADER + PIXELS + chunk("IEND", ByteArray(1)),
            "no size" to SIGNATURE + chunk("IHDR", word(0) + word(16) + bytes(8, 0, 0, 0, 0)) + PIXELS + FINISH,
            "no height" to SIGNATURE + chunk("IHDR", word(16) + word(0) + bytes(8, 0, 0, 0, 0)) + PIXELS + FINISH,
            "a header too long" to SIGNATURE + chunk("IHDR", word(16) + word(16) + bytes(8, 0, 0, 0, 0, 0)) + PIXELS + FINISH,
            "a chunk longer than any file" to SIGNATURE + word(-1) + ascii("IHDR"),
        )

        refused.forEach { (what, file) ->
            assertThrows(what, NotPlain::class.java) { png(file) }
        }
    }

    @Test
    fun aPngWithAWrongChecksumOrCutShortIsRefused() {
        (SIGNATURE.size until PNG.size).forEach { at ->
            notPlain { png(PNG.copyOf(at)) }
            notPlain { png(PNG.copyOf().also { it[at] = (it[at] + 1).toByte() }) }
        }
    }
}
