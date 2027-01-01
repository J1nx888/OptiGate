package org.optigate.app.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.Mp4Files.Track
import org.optigate.app.core.Mp4Files.box
import org.optigate.app.core.Mp4Files.full
import org.optigate.app.core.Mp4Files.picture
import org.optigate.app.core.Mp4Files.sound
import org.optigate.app.core.Mp4Files.stripped
import org.optigate.app.core.Mp4Files.text
import org.optigate.app.core.Mp4Files.video

/** A flagged video without its metadata (internal #534 step 4c): only what the box allows, the picture and sound copied unchanged. */
class VideoStrippingTest {

    private val picture = Track("vide", listOf(300, 200, 250, 100), listOf(2, 2), picture())

    private val voice = Track("soun", listOf(40, 40, 40), listOf(2, 1), sound())

    private val place = box("udta", box("©xyz", text("+40.7128-074.0060/")))

    private fun kinds(file: ByteArray): List<String> = IsoBox("file", file).children().map { it.kind }

    private fun movie(file: ByteArray): IsoBox = IsoBox("file", file).children().first { it.kind == "moov" }

    private fun all(box: IsoBox): List<String> =
        box.children(STARTS[box.kind] ?: 0).flatMap { child -> listOf(child.kind) + if (child.kind in CONTAINERS) all(child) else emptyList() }

    /** Every chunk's bytes as the tracks find them, in the tracks' order. */
    private fun media(file: ByteArray): List<List<Byte>> {
        val traks = movie(file).children().filter { it.kind == "trak" }

        return traks.flatMap { trak ->
            val stbl = trak.children().first { it.kind == "mdia" }.children().first { it.kind == "minf" }.children().first { it.kind == "stbl" }.children().associateBy { it.kind }
            val table = ChunkTable(stbl.getValue("stsc"), stbl.getValue("stsz"), stbl["stco"] ?: stbl.getValue("co64"))

            table.chunks.map { file.copyOfRange(it.start.toInt(), it.end.toInt()).toList() }
        }
    }

    @Test
    fun aPlainVideoKeepsItsPictureAndSoundUnchanged() {
        val file = video(listOf(picture, voice))
        val plain = stripped(file)

        assertEquals(listOf("ftyp", "moov", "mdat"), kinds(plain))
        assertEquals(media(file), media(plain))
    }

    @Test
    fun wherePlaceAndOtherMetadataAreIsLeftOut() {
        val file = video(
            listOf(picture, voice),
            topBefore = box("free", ByteArray(64)),
            moovExtra = place + full("meta", text("hdlr")) + box("uuid", ByteArray(16)),
            trakExtra = box("udta", text("name")),
            samplesExtra = box("subs", ByteArray(8)),
            after = text("SEFH") + ByteArray(40) + text("SEFT"),
        )
        val plain = stripped(file)
        val inside = all(movie(plain))

        assertEquals(listOf("ftyp", "moov", "mdat"), kinds(plain))
        assertFalse(inside.any { it in setOf("udta", "meta", "uuid", "free", "subs", "©xyz") })
        assertFalse(String(plain, Charsets.ISO_8859_1).contains("+40.7128"))
        assertEquals(media(video(listOf(picture, voice))), media(plain))
    }

    @Test
    fun gapsAndOtherTracksLeaveTheMediaData() {
        val timed = Track("meta", listOf(9, 9), listOf(1, 1), box("mett", ByteArray(8)))
        val file = video(listOf(picture, timed, voice), gap = 7)
        val plain = stripped(file)
        val mdat = IsoBox("file", plain).children().first { it.kind == "mdat" }

        assertEquals(picture.sizes.sum() + voice.sizes.sum(), mdat.payload.size)
        assertEquals(2, movie(plain).children().count { it.kind == "trak" })
        assertEquals(media(file).let { it.take(2) + it.drop(4) }, media(plain))
    }

    @Test
    fun theMovieComesFirstWhereverItWas() {
        assertEquals(stripped(video(listOf(picture, voice))).toList(), stripped(video(listOf(picture, voice), moovFirst = true)).toList())
    }

    @Test
    fun longOffsetsStayLong() {
        val plain = stripped(video(listOf(Track("vide", picture.sizes, picture.perChunk, picture(), long = true), voice)))

        assertTrue("co64" in all(movie(plain)))
        assertEquals(media(video(listOf(picture, voice))), media(plain))
    }

    @Test
    fun onlyKnownBrandsAreKept() {
        val ftyp = IsoBox("file", stripped(video(listOf(picture)))).children().first()

        assertArrayEquals(text("mp42") + ByteArray(4) + text("isom"), ftyp.payload)
        assertThrows(NotPlain::class.java) { stripped(video(listOf(picture), brand = "heic")) }
    }

    @Test
    fun aColourProfileAndUnknownPictureBoxesAreLeftOut() {
        val described = Track("vide", picture.sizes, picture.perChunk, picture("hvc1", box("colr", text("prof"), ByteArray(20)), box("pasp", ByteArray(8)), box("clli", ByteArray(4))))
        val entry = movie(stripped(video(listOf(described)))).let { all(it) }

        assertTrue("hvcC" in entry && "pasp" in entry)
        assertFalse("colr" in entry || "clli" in entry)
    }

    @Test
    fun aSoundThatIsntPlainAacIsLeftOutAndThePictureKept() {
        val other = Track("soun", listOf(40, 40), listOf(1, 1), sound(kind = "samr"))
        val plain = stripped(video(listOf(picture, other)))

        assertEquals(1, movie(plain).children().count { it.kind == "trak" })
    }

    @Test
    fun notOnePictureIsNotPlain() {
        assertThrows(NotPlain::class.java) { stripped(video(listOf(voice))) }
        assertThrows(NotPlain::class.java) { stripped(video(listOf(picture, picture))) }
        assertThrows(NotPlain::class.java) { stripped(video(listOf(Track("vide", picture.sizes, picture.perChunk, picture("vp09"))))) }
    }

    @Test
    fun aVideoInFragmentsOrWithTwoMediaDataIsNotPlain() {
        assertThrows(NotPlain::class.java) { stripped(video(listOf(picture), after = box("moof", ByteArray(8)))) }
        assertThrows(NotPlain::class.java) { stripped(video(listOf(picture), after = box("mdat", ByteArray(8)))) }
    }

    @Test
    fun aChunkOutsideTheMediaDataIsNotPlain() {
        val file = video(listOf(picture))
        val broken = file.copyOf()
        val stco = String(broken, Charsets.ISO_8859_1).indexOf("stco")

        java.nio.ByteBuffer.wrap(broken).putInt(stco + 12, 1)

        assertThrows(NotPlain::class.java) { stripped(broken) }
    }

    @Test
    fun aDataReferenceElsewhereIsNotPlain() {
        val file = video(listOf(picture))
        val broken = file.copyOf()
        val url = String(broken, Charsets.ISO_8859_1).indexOf("url ")

        broken[url + 7] = 0

        assertThrows(NotPlain::class.java) { stripped(broken) }
    }

    private companion object {
        val CONTAINERS = setOf("moov", "trak", "edts", "mdia", "minf", "dinf", "stbl", "stsd", "avc1", "hvc1", "mp4a")

        /** Where a box's own boxes start, after its fields. */
        val STARTS = mapOf("stsd" to 8, "avc1" to 78, "hvc1" to 78, "mp4a" to 28)
    }
}
