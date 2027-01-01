package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Covering a picture with squares. */
class TilingTest {

    @Test
    fun everyPixelIsInASquareAndHalfOfEachInTheNext() {
        listOf(1 to 1, 10 to 10, 11 to 10, 15 to 9, 10 to 31, 47 to 23).forEach { (width, height) ->
            val tiles = Tiling(10, 5).over(width, height)

            (0 until width).forEach { x ->
                (0 until height).forEach { y ->
                    assertTrue("$width x $height: $x, $y", tiles.any { x in it.left until it.right && y in it.top until it.bottom })
                }
            }
            assertEquals(tiles.size, tiles.distinct().size)
            assertTrue(tiles.all { it.left >= 0 && it.top >= 0 && it.right <= width && it.bottom <= height })
            assertTrue(tiles.all { it.width == minOf(10, width) && it.height == minOf(10, height) })
        }
    }

    @Test
    fun aThingHalfASquareWideIsWholeInOne() {
        val tiles = Tiling(10, 5).over(43, 10)

        (0..38).forEach { at -> assertTrue("$at", tiles.any { it.left <= at && it.right >= at + 5 }) }
    }

    @Test
    fun aTileIsMovedAndInset() {
        val tile = Tile(10, 20, 110, 220)

        assertEquals(Tile(13, 25, 113, 225), tile.moved(3, 5))
        assertEquals(Tile(18, 28, 102, 212), tile.inset(8))
        assertEquals(84 to 184, tile.inset(8).let { it.width to it.height })
    }

    @Test
    fun squaresThatLeaveSomethingOutAreRefused() {
        assertThrows(IllegalArgumentException::class.java) { Tiling(10, 11) }
        assertThrows(IllegalArgumentException::class.java) { Tiling(10, 0) }
    }
}

/** Finding photos inside a picture (internal #534 slice 3d). Compared with the measured one on the PC, box for box. */
class PhotoFinderTest {

    private val white = 0xFF shl 24 or 0xFFFFFF

    private fun boxes(pixels: IntArray, width: Int, height: Int): List<Tile> = PhotoFinder(pixels, width, height).find().map { it.box }

    /** A picture of one colour, with noise (a photo, to the finder) where `photo` says. */
    private fun picture(width: Int, height: Int, shades: Int = 256, photo: (Int, Int) -> Boolean): IntArray {
        val random = java.util.Random(7)

        return IntArray(width * height) { at ->
            val shade = random.nextInt(shades) * (256 / shades)

            if (photo(at % width, at / width)) 0xFF shl 24 or (shade shl 16) or (shade shl 8) or shade else white
        }
    }

    @Test
    fun aPhotoIsFoundWithAtMostAWindowAroundIt() {
        listOf(48, 100, 300).forEach { side ->
            listOf(0, 7, 16, 33).forEach { at ->
                val found = boxes(picture(400, 500) { x, y -> x in at until at + side && y in at until at + side }, 400, 500).single()

                assertTrue("$side at $at: $found", found.left <= at && found.top <= at && found.right >= at + side && found.bottom >= at + side)
                assertTrue("$side at $at: $found", found.left >= at - 32 && found.top >= at - 32 && found.right <= at + side + 32 && found.bottom <= at + side + 32)
            }
        }
    }

    /** A photo of noise between two brightnesses on a page, as dark or as flat as they are. */
    private fun noise(darkest: Int, brightest: Int, page: Int = white, side: Int = 200): IntArray {
        val random = java.util.Random(7)

        return IntArray(400 * 400) { at ->
            val shade = darkest + random.nextInt(brightest - darkest + 1)

            if (at % 400 in 100 until 100 + side && at / 400 in 100 until 100 + side) 0xFF shl 24 or (shade shl 16) or (shade shl 8) or shade else page
        }
    }

    @Test
    fun oneColourTwoAndFewShadesAreNoPhoto() {
        assertEquals(emptyList<Tile>(), boxes(picture(200, 200) { _, _ -> false }, 200, 200))

        listOf(2, 4).forEach { shades -> assertEquals(emptyList<Tile>(), boxes(picture(200, 200, shades) { _, _ -> true }, 200, 200)) }

        assertEquals(1, boxes(picture(200, 200, shades = 16) { _, _ -> true }, 200, 200).size)
    }

    /** Next to a page much brighter or darker than itself, a dark or flat one's box stops up to a window short of its edges. */
    @Test
    fun aDarkOrFlatPhotoIsFound() {
        listOf(0 to 40, 0 to 12, 100 to 140, 240 to 255, 0 to 255).forEach { (darkest, brightest) ->
            listOf(white, 0xFF shl 24, 0xFF shl 24 or 0x808080).forEach { page ->
                val box = boxes(noise(darkest, brightest, page), 400, 400).single()

                assertTrue("$darkest to $brightest: $box", box.left in 68..132 && box.right in 268..332 && box.top in 68..132 && box.bottom in 268..332)
            }
        }
    }

    @Test
    fun itsContrastIsItsOwnNotThePagesAroundIt() {
        listOf(0 to 40, 0 to 12, 100 to 140, 0 to 100, 0 to 255, 100 to 255).forEach { (darkest, brightest) ->
            listOf(white, 0xFF shl 24).forEach { page ->
                val found = PhotoFinder(noise(darkest, brightest, page), 400, 400).find().single()
                val expected = (brightest - darkest) * 9 / 10

                assertTrue("$darkest to $brightest: ${found.contrast}", found.contrast in expected - 4..expected + 4)
            }
        }
    }

    @Test
    fun contrastLeavesOutTheDarkestAndBrightestTwentieth() {
        val pixels = IntArray(400 * 400) { at ->
            val shade = when (at % 25) {
                0 -> 0
                1 -> 255
                else -> 100 + at / 400 * 40 / 400 + at % 3
            }

            0xFF shl 24 or (shade shl 16) or (shade shl 8) or shade
        }

        assertTrue(PhotoFinder(pixels, 400, 400).find().all { it.contrast < 60 })
    }

    @Test
    fun aBlankPartIsNoPhotoHoweverNoisy() {
        assertEquals(emptyList<Tile>(), boxes(noise(100, 108, page = 0xFF shl 24 or (104 * 0x010101)), 400, 400))
        assertEquals(1, boxes(noise(100, 112, page = 0xFF shl 24 or (104 * 0x010101)), 400, 400).size)
    }

    @Test
    fun twoApartAreTwoAndTwoCloseTogetherOne() {
        fun count(gap: Int) = boxes(picture(500, 120) { x, _ -> x < 120 || x in 120 + gap until 240 + gap }, 500, 120).size

        assertEquals(1, count(8))
        assertEquals(1, count(32))
        assertEquals(2, count(48))
        assertEquals(2, count(120))
    }

    @Test
    fun onePhotoInAnyShapeIsOne() {
        fun count(photo: (Int, Int) -> Boolean) = boxes(picture(400, 400, photo = photo), 400, 400).size

        assertEquals(1, count { x, y -> x < 100 || x >= 300 || y >= 300 })
        assertEquals(1, count { x, y -> x < 100 || x >= 300 || y < 100 })
        assertEquals(1, count { x, y -> y < 100 || y >= 300 || x < 100 })
        assertEquals(1, count { x, y -> y < 100 || y >= 300 || x >= 300 })
    }

    @Test
    fun theLastWindowsEndAtTheEdges() {
        assertEquals(Tile(218, 0, 250, 100), boxes(picture(250, 100) { x, _ -> x >= 230 }, 250, 100).single())
        assertEquals(Tile(0, 218, 100, 250), boxes(picture(100, 250) { _, y -> y >= 230 }, 100, 250).single())
    }

    @Test
    fun twoWindowsAreAPhoto() {
        assertEquals(listOf(Tile(0, 0, 48, 32)), boxes(picture(48, 32) { _, _ -> true }, 48, 32))
    }

    @Test
    fun aPictureUpToItsEdgesIsFoundWhole() {
        listOf(33 to 48, 100 to 35, 250 to 251).forEach { (width, height) ->
            assertEquals(listOf(Tile(0, 0, width, height)), boxes(picture(width, height) { _, _ -> true }, width, height))
        }
    }

    @Test
    fun oneWindowAloneIsntAPhoto() {
        assertEquals(emptyList<Tile>(), boxes(picture(32, 32) { _, _ -> true }, 32, 32))
        assertEquals(emptyList<Tile>(), boxes(picture(1, 1) { _, _ -> true }, 1, 1))
    }

    @Test
    fun brightnessIsWhatCountsInAnyColour() {
        listOf(16, 8).forEach { channel ->
            val random = java.util.Random(7)
            val pixels = IntArray(100 * 100) { 0xFF shl 24 or (random.nextInt(256) shl channel) }

            assertEquals(1, PhotoFinder(pixels, 100, 100).find().size)
        }
    }

    @Test
    fun pixelsThatArentThePicturesAreRefused() {
        assertThrows(IllegalArgumentException::class.java) { PhotoFinder(IntArray(5), 2, 3) }
        assertThrows(IllegalArgumentException::class.java) { PhotoFinder(IntArray(0), 0, 0) }
    }
}

/** How bright a picture's parts are (internal #534 slice 3d). */
class BrightnessTest {

    private fun of(vararg pixels: Int) = Brightness(pixels, pixels.size, 1)

    private fun line(vararg levels: Int) = of(*levels.map { 0xFF shl 24 or it * 0x010101 }.toIntArray())

    private fun all(brightness: Brightness) = Tile(0, 0, brightness.width, brightness.height)

    @Test
    fun brightnessIsWhatTheEyeSees() {
        val levels = listOf(0xFF0000 to 76, 0x00FF00 to 150, 0x0000FF to 29, 0xFFFFFF to 255, 0x000000 to 0, 0x808080 to 128)

        levels.forEach { (colour, level) ->
            assertEquals(Integer.toHexString(colour), level, of(0xFF shl 24 or colour).let { it.levels(all(it)) }.indexOfFirst { it > 0 })
        }
    }

    @Test
    fun onlyThePartCounts() {
        val picture = Brightness(IntArray(16) { 0xFF shl 24 or it * 0x010101 }, 4, 4)

        assertEquals(listOf(5, 6, 9, 10), picture.levels(Tile(1, 1, 3, 3)).withIndex().filter { it.value > 0 }.map { it.index })
    }

    @Test
    fun contrastLeavesOutATwentiethAtEachEnd() {
        val twenty = IntArray(20) { 100 }.also { it[0] = 10 }.also { it[19] = 240 }

        assertEquals(0, line(*twenty).let { it.contrast(all(it)) })
        assertEquals(90, line(*twenty.also { it[1] = 10 }).let { it.contrast(all(it)) })
        assertEquals(230, line(*twenty.also { it[18] = 240 }).let { it.contrast(all(it)) })
        assertEquals(50, line(10, 60).let { it.contrast(all(it)) })
        assertEquals(0, line(10).let { it.contrast(all(it)) })
        assertEquals(255, line(0, 255).let { it.contrast(all(it)) })
    }

    @Test
    fun pixelsThatArentThePicturesAreRefused() {
        assertThrows(IllegalArgumentException::class.java) { Brightness(IntArray(5), 2, 3) }
        assertThrows(IllegalArgumentException::class.java) { Brightness(IntArray(0), 0, 0) }
        assertThrows(IllegalArgumentException::class.java) { Brightness(IntArray(6), -2, -3) }
    }
}

/** Several photos found as one (internal #534 slice 3d). */
class SeveralPhotosTest {

    /** Noise where `photo` says, a page of one shade elsewhere. */
    private fun several(width: Int, height: Int, box: Tile = Tile(0, 0, width, height), page: Int = 255, photo: (Int, Int) -> Boolean): Boolean {
        val random = java.util.Random(7)
        val pixels = IntArray(width * height) { at ->
            val shade = random.nextInt(256)

            0xFF shl 24 or (if (photo(at % width, at / width)) shade else page) * 0x010101
        }

        return SeveralPhotos(Brightness(pixels, width, height)).within(box)
    }

    @Test
    fun oneIsOne() {
        assertFalse(several(200, 200) { _, _ -> true })
        assertFalse(several(200, 200) { x, y -> x in 30..170 && y in 30..170 })
        assertFalse(several(400, 100) { _, _ -> true })
    }

    @Test
    fun twoSideBySideOrOneAboveTheOtherAreSeveral() {
        listOf(1, 2, 24).forEach { gap ->
            listOf(0, 128, 255).forEach { page ->
                assertTrue("$gap", several(200 + gap, 100, page = page) { x, _ -> x < 100 || x >= 100 + gap })
                assertTrue("$gap", several(100, 200 + gap, page = page) { _, y -> y < 100 || y >= 100 + gap })
            }
        }
    }

    @Test
    fun aGridIsSeveralHoweverItIsCut() {
        assertTrue(several(212, 212) { x, y -> (x < 100 || x >= 112) && (y < 100 || y >= 112) })
        // One wide above two narrow ones: cut first into rows, then one row into columns.
        assertTrue(several(212, 212) { x, y -> y < 100 || y >= 112 && (x < 100 || x >= 112) })
        // Side by side, the right one of two: only the columns go from edge to edge.
        assertTrue(several(212, 212) { x, y -> x < 100 || x >= 112 && (y < 100 || y >= 112) })
    }

    @Test
    fun aLineAcrossOnePartIsNoGap() {
        assertFalse(several(200, 200) { x, y -> !(y in 95..105 && x < 150) })
        assertFalse(several(200, 200) { x, y -> !(x in 95..105 && y < 150) })
    }

    @Test
    fun aLineOfALittleNoiseIsAGap() {
        fun gap(noise: Int): Boolean {
            val random = java.util.Random(7)
            val pixels = IntArray(200 * 200) { at ->
                val shade = if (at / 200 in 95..105) 200 + (at % 200) * noise / 200 else random.nextInt(256)

                0xFF shl 24 or shade * 0x010101
            }

            return SeveralPhotos(Brightness(pixels, 200, 200)).within(Tile(0, 0, 200, 200))
        }

        assertTrue(gap(20))
        assertFalse(gap(40))
    }

    @Test
    fun somethingNarrowBesideAPhotoIsNone() {
        assertFalse(several(230, 200) { x, _ -> x < 200 || x >= 215 })
        assertFalse(several(236, 40) { x, _ -> x < 200 || x >= 215 })
        assertTrue(several(236, 200) { x, _ -> x < 200 || x >= 215 })
    }

    @Test
    fun twoInAMargin() {
        assertTrue(several(300, 300) { x, y -> x in 40..260 && (y in 40..140 || y in 160..260) })
        assertTrue(several(300, 300) { x, y -> y in 40..260 && (x in 40..140 || x in 160..260) })
    }

    @Test
    fun onlyTheBoxIsLookedAt() {
        val two = { x: Int, y: Int -> y < 100 && (x < 100 || x >= 112) }

        assertTrue(several(212, 200, Tile(0, 0, 212, 100), photo = two))
        assertFalse(several(212, 200, Tile(0, 0, 100, 100), photo = two))
        assertTrue(several(400, 300, Tile(50, 60, 262, 160)) { x, y -> x in 50 until 262 && y in 60 until 160 && x !in 150 until 162 })
    }

    /** As before, with noise all around the box. */
    private fun amongOthers(box: Tile, page: Int = 255, photo: (Int, Int) -> Boolean): Boolean =
        several(500, 500, box, page) { x, y ->
            x !in box.left until box.right || y !in box.top until box.bottom || photo(x - box.left, y - box.top)
        }

    @Test
    fun whatIsAroundTheBoxChangesNothing() {
        val box = Tile(100, 50, 312, 262)

        assertTrue(amongOthers(box) { x, _ -> x < 100 || x >= 112 })
        assertTrue(amongOthers(box) { _, y -> y < 100 || y >= 112 })
        assertFalse(amongOthers(box) { _, _ -> true })
        assertFalse(amongOthers(Tile(100, 110, 400, 410)) { x, y -> x in 40..260 && y in 40..260 })
        assertFalse(amongOthers(Tile(110, 100, 410, 400)) { x, y -> x in 40..260 && y in 40..260 })
        assertTrue(amongOthers(Tile(100, 110, 400, 410)) { x, y -> x in 40..260 && (y in 40..140 || y in 160..260) })
        assertTrue(amongOthers(Tile(100, 110, 400, 410)) { x, y -> y in 40..260 && (x in 40..140 || x in 160..260) })
        assertTrue(amongOthers(Tile(130, 90, 342, 302)) { x, y -> y < 100 || y >= 112 && (x < 100 || x >= 112) })
        assertTrue(amongOthers(Tile(130, 90, 342, 302)) { x, y -> x < 100 || x >= 112 && (y < 100 || y >= 112) })
    }

    @Test
    fun aMarginOfAnotherShadeIsTakenOffFirst() {
        fun onPage(photo: (Int, Int) -> Boolean): Boolean {
            val random = java.util.Random(7)
            val pixels = IntArray(300 * 300) { at ->
                val (x, y) = at % 300 to at / 300
                val shade = if (x !in 40..260 || y !in 40..260) 255 else if (photo(x, y)) random.nextInt(256) else 0

                0xFF shl 24 or shade * 0x010101
            }

            return SeveralPhotos(Brightness(pixels, 300, 300)).within(Tile(0, 0, 300, 300))
        }

        assertTrue(onPage { x, _ -> x !in 141..159 })
        assertTrue(onPage { _, y -> y !in 141..159 })
        assertFalse(onPage { _, _ -> true })
    }

    @Test
    fun theSizesThatCount() {
        // What is left of it is no more than 48 px either way.
        assertFalse(several(48, 260) { _, y -> y < 200 || y >= 212 })
        assertTrue(several(48, 261) { _, y -> y < 200 || y >= 212 })
        // Less than 48 px across isn't cut.
        assertFalse(several(212, 47) { x, _ -> x < 100 || x >= 112 })
        assertTrue(several(212, 48) { x, _ -> x < 100 || x >= 112 })
        // A run of 15 lines is none, one of 16 is.
        assertFalse(several(229, 200) { x, _ -> x < 200 || x >= 214 })
        assertTrue(several(230, 200) { x, _ -> x < 200 || x >= 214 })
    }

    @Test
    fun theFinderSaysIt() {
        val random = java.util.Random(7)
        val pixels = IntArray(400 * 200) { at ->
            val inside = at / 400 in 20 until 180 && (at % 400 in 20 until 140 || at % 400 in 148 until 268)

            0xFF shl 24 or (if (inside) random.nextInt(256) else 255) * 0x010101
        }

        assertTrue(PhotoFinder(pixels, 400, 200).find().single().several)
        assertFalse(PhotoFinder(pixels.mapIndexed { at, pixel -> if (at % 400 >= 144) 0xFF shl 24 or 0xFFFFFF else pixel }.toIntArray(), 400, 200).find().single().several)
    }
}

/** Which pieces the closer look scores (internal #534 slice 3d, design note 4.7). */
class CloserPiecesTest {

    private fun photo(box: Tile, contrast: Int = 255, several: Boolean = false) = FoundPhoto(box, contrast, several)

    private fun pieces(vararg photos: Tile): List<CloserPiece> = checkNotNull(CloserPieces.of(1_080, 2_340, photos.map { photo(it) }))

    private fun ofPhotos(vararg photos: Tile): List<CloserPiece> = pieces(*photos).drop(pieces().size)

    @Test
    fun aPictureWithoutPhotosIsCoveredByLargeSquaresThatDecide() {
        val squares = pieces()

        assertEquals(Tiling(512, 256).over(1_080, 2_340) + Tiling(768, 384).over(1_080, 2_340), squares.map { it.tile })
        assertTrue(squares.all { it.limit == CloserLimit.STRICT && it.decides })
    }

    @Test
    fun aFoundPhotoIsCutOutFourWays() {
        val photo = Tile(100, 200, 350, 420)
        val cut = ofPhotos(photo)

        assertEquals(listOf(photo, Tile(108, 208, 342, 412), Tile(116, 216, 334, 404), Tile(124, 224, 326, 396)), cut.map { it.tile })
        assertTrue(cut.all { it.limit == CloserLimit.FOUND_PHOTO })
    }

    @Test
    fun onlyTheWholeBoxOfALargeOneDecides() {
        assertEquals(listOf(true, false, false, false), ofPhotos(Tile(0, 0, 256, 100)).map { it.decides })
        assertEquals(listOf(true, false, false, false), ofPhotos(Tile(0, 0, 100, 256)).map { it.decides })
        assertEquals(listOf(false, false, false, false), ofPhotos(Tile(0, 0, 255, 255)).map { it.decides })
    }

    @Test
    fun aLargeOneIsCoveredBySquaresOfItsOwnToo() {
        val photo = Tile(100, 300, 900, 1_400)
        val inside = ofPhotos(photo).drop(4)

        assertEquals(Tiling(384, 192).over(800, 1_100).map { it.moved(100, 300) }, inside.map { it.tile })
        assertTrue(inside.all { it.limit == CloserLimit.FOUND_PHOTO && !it.decides })
        assertTrue(inside.all { it.tile.left >= 100 && it.tile.top >= 300 && it.tile.right <= 900 && it.tile.bottom <= 1_400 })
        assertEquals(4, ofPhotos(Tile(0, 0, 384, 384)).size)
        assertTrue(ofPhotos(Tile(0, 0, 385, 100)).size > 4)
    }

    @Test
    fun emojiArentLookedAt() {
        assertEquals(0, ofPhotos(Tile(0, 0, 96, 96)).size)
        assertEquals(4, ofPhotos(Tile(0, 0, 97, 96)).size)
        assertEquals(4, ofPhotos(Tile(0, 0, 96, 97)).size)
    }

    @Test
    fun aNarrowOneIsCutOutAsFarAsItGoes() {
        assertEquals(listOf(40, 24), ofPhotos(Tile(0, 0, 200, 40)).map { it.tile.height })
    }

    @Test
    fun aPictureWithAPhotoTooDarkOrFlatToJudgeIsntSent() {
        val box = Tile(0, 0, 200, 200)

        assertNull(CloserPieces.of(1_080, 2_340, listOf(photo(box, contrast = 79))))
        assertNull(CloserPieces.of(1_080, 2_340, listOf(photo(box), photo(box, contrast = 0), photo(box))))
        assertTrue(CloserPieces.of(1_080, 2_340, listOf(photo(box, contrast = 80))) != null)
        assertTrue(CloserPieces.of(1_080, 2_340, listOf(photo(Tile(0, 0, 96, 96), contrast = 0))) != null)
    }

    @Test
    fun aPictureWithSeveralPhotosFoundAsOneIsntSent() {
        val box = Tile(0, 0, 200, 200)

        assertNull(CloserPieces.of(1_080, 2_340, listOf(photo(box), photo(box, several = true))))
        assertTrue(CloserPieces.of(1_080, 2_340, listOf(photo(Tile(0, 0, 96, 96), several = true))) != null)
    }

    @Test
    fun everyPhotoIsLookedAt() {
        assertEquals(8, ofPhotos(Tile(0, 0, 200, 200), Tile(400, 0, 600, 200)).size)
    }

    @Test
    fun aPictureTooLargeOrWithTooManyPiecesIsntLookedAt() {
        assertTrue(CloserPieces.fit(4_000, 4_000))
        assertFalse(CloserPieces.fit(4_001, 4_000))
        assertFalse(CloserPieces.fit(60_000, 60_000))
        assertThrows(IllegalArgumentException::class.java) { CloserPieces.of(4_001, 4_000, emptyList()) }
        assertThrows(IllegalArgumentException::class.java) { CloserPieces.of(0, 5, emptyList()) }

        val most = (CloserPieces.MOST - pieces().size) / 4
        val photos = List(most + 1) { photo(Tile(0, 0, 200, 200)) }

        assertEquals(pieces().size + 4 * most, checkNotNull(CloserPieces.of(1_080, 2_340, photos.take(most))).size)
        assertNull(CloserPieces.of(1_080, 2_340, photos))
    }
}

/** Whether a picture flagged only for its words may be sent (design note 4.7). */
class CloserLookTest {

    private val item = FoundItem("images:42", FoundItem.Source.INDEX, 1_000L, "IMG_1.jpg", 2_048L, "image/jpeg", "DCIM/Camera/", "com.camera")

    private val photo = ScannedPhoto(item, width = 40, height = 30, contentHash = "ab12")

    private val rule = VerdictRule(CautionLevel.STANDARD, VerdictRule.SCENE_THRESHOLD)

    private val look = CloserLook(rule, CautionLevel.STANDARD)

    private val words = PictureWords("all of it", listOf("it"), setOf("bullying"))

    private val first = rule.withWords(Verdict.Clean, photo, words) as Verdict.OtherFlag

    private val calm = score(0.19f, 0.29f)

    private val unsure = score(0.2f, 0f)

    private val sexual = score(0.3f, 0.4f)

    private fun score(nsfw: Float, explicit: Float, decides: Boolean = true, limit: CloserLimit = CloserLimit.STRICT) =
        CloserScore(NudityScores(nsfw, explicit), limit, decides)

    private fun verdict(vararg scores: CloserScore, again: PictureWords? = words): Verdict? = look.verdict(first, photo, scores.asSequence()) { again }

    @Test
    fun calmEverywhereAndStillFlaggedIsTheSameAlertAgain() {
        val verdict = verdict(calm, calm, score(0.19f, 0.29f, decides = false)) as Verdict.OtherFlag

        assertEquals(FlaggedBy.WORDS, verdict.record.flaggedBy)
        assertEquals(listOf("bullying"), verdict.record.categories)
    }

    @Test
    fun eitherModelAtStrictAnywhereIsNotSure() {
        listOf(unsure, score(0f, 0.3f), score(1f, 0f), score(0f, 1f), score(0.2f, 0f, decides = false), score(0f, 0.3f, decides = false)).forEach { one ->
            listOf(listOf(one, calm, calm), listOf(calm, one, calm), listOf(calm, calm, one)).forEach { assertNull(verdict(*it.toTypedArray())) }
        }
    }

    @Test
    fun bothModelsAtThePhonesLevelMakeItSexualWithItsWords() {
        listOf(listOf(sexual, calm), listOf(calm, sexual), listOf(unsure, sexual)).forEach {
            val verdict = verdict(*it.toTypedArray()) as Verdict.SexualPath

            assertEquals(setOf("nudity", "bullying"), verdict.record.categories.toSet())
            assertEquals("all of it", verdict.record.words?.text)
            assertEquals(FlaggedBy.PICTURE, verdict.record.flaggedBy)
        }
    }

    @Test
    fun aFoundPhotoIsHeldToLowerScores() {
        assertEquals(0.2f to 0.3f, CautionLevel.STRICT.marqo to CautionLevel.STRICT.nudenet)
        assertNull(verdict(calm, score(0.15f, 0f, limit = CloserLimit.FOUND_PHOTO)))
        assertNull(verdict(calm, score(0f, 0.2f, limit = CloserLimit.FOUND_PHOTO)))
        assertTrue(verdict(calm, score(0.149f, 0.199f, limit = CloserLimit.FOUND_PHOTO)) is Verdict.OtherFlag)
        assertTrue(verdict(calm, score(0.199f, 0.299f)) is Verdict.OtherFlag)
    }

    @Test
    fun aPieceThatDoesntDecideOnlyMakesItUnsure() {
        assertNull(verdict(score(1f, 1f, decides = false), calm))
        assertTrue(verdict(score(1f, 1f, decides = false), sexual) is Verdict.SexualPath)
    }

    @Test
    fun itsWordsMustStillFlagIt() {
        assertNull(verdict(calm, again = null))
        assertNull(verdict(calm, again = PictureWords("all of it", emptyList(), emptySet())))
        assertEquals(listOf("drugs"), (verdict(calm, again = PictureWords("x", listOf("x"), setOf("drugs"))) as Verdict.OtherFlag).record.categories)
    }

    @Test
    fun wordsAreReadAgainOnlyWhenItIsSure() {
        listOf(unsure, sexual).forEach { one -> look.verdict(first, photo, sequenceOf(one)) { throw AssertionError("read again") } }
    }

    @Test
    fun nothingMoreIsScoredOnceItIsSexual() {
        val scores = sequence {
            yield(sexual)
            throw AssertionError("scored on")
        }

        assertTrue(look.verdict(first, photo, scores) { words } is Verdict.SexualPath)
    }

    @Test
    fun theLevelIsThePhones() {
        val strict = CloserLook(rule, CautionLevel.STRICT)

        assertTrue(strict.verdict(first, photo, sequenceOf(score(0.2f, 0.3f))) { words } is Verdict.SexualPath)
        assertNull(verdict(score(0.2f, 0.3f)))
    }

    @Test
    fun onlyForOneFlaggedOnlyForItsWords() {
        val shown = Verdict.OtherFlag(photo.record("weapons", CautionLevel.STANDARD), MediaRef(item.key))

        assertThrows(IllegalArgumentException::class.java) { look.verdict(shown, photo, sequenceOf(calm)) { words } }
    }
}
