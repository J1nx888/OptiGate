package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Test

/** A file's kind from its first bytes (internal #534, design note 4.2 #5): never from its name. */
class FileHeadTest {

    private fun bytes(vararg values: Int): ByteArray = ByteArray(values.size) { values[it].toByte() }

    private fun ascii(text: String): ByteArray = text.toByteArray(Charsets.US_ASCII)

    /** An ISO media file's start: a box size, "ftyp" and the brand. */
    private fun iso(brand: String): ByteArray = bytes(0, 0, 0, 24) + ascii("ftyp$brand") + bytes(0, 0, 0, 0)

    private fun kind(head: ByteArray) = FileHead(head).kind

    @Test
    fun photosAreImages() {
        assertEquals(FileHead.Kind.IMAGE, kind(bytes(255, 216, 255, 224)))
        assertEquals(FileHead.Kind.IMAGE, kind(bytes(137, 80, 78, 71, 13, 10, 26, 10)))
        assertEquals(FileHead.Kind.IMAGE, kind(ascii("GIF89a")))
        assertEquals(FileHead.Kind.IMAGE, kind(ascii("RIFF") + bytes(0, 0, 0, 0) + ascii("WEBP")))
        assertEquals(FileHead.Kind.IMAGE, kind(iso("heic")))
        assertEquals(FileHead.Kind.IMAGE, kind(iso("avif")))
    }

    @Test
    fun moviesAreVideos() {
        assertEquals(FileHead.Kind.VIDEO, kind(iso("isom")))
        assertEquals(FileHead.Kind.VIDEO, kind(iso("3gp5")))
        assertEquals(FileHead.Kind.VIDEO, kind(bytes(26, 69, 223, 163, 1)))
    }

    @Test
    fun anythingElseIsNeither() {
        assertEquals(FileHead.Kind.OTHER, kind(ascii("%PDF-1.7")))
        assertEquals(FileHead.Kind.OTHER, kind(ascii("RIFF") + bytes(0, 0, 0, 0) + ascii("WAVE")))
        assertEquals(FileHead.Kind.OTHER, kind(bytes(255, 216)))
        assertEquals(FileHead.Kind.OTHER, kind(ByteArray(0)))
    }
}
