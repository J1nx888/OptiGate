package org.optigate.app.core

import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer

/**
 * Small made-up MP4 files for the stripper's tests (internal #534 step 4c), built
 * like tests/test_plain_video.py builds them for the box: boxes, tracks
 * with their sample tables, and media data whose chunks the tables find.
 */
object Mp4Files {

    fun box(kind: String, vararg parts: ByteArray): ByteArray {
        val payload = parts.fold(ByteArray(0)) { all, part -> all + part }

        return ByteBuffer.allocate(8 + payload.size).putInt(8 + payload.size).put(kind.toByteArray(Charsets.ISO_8859_1)).put(payload).array()
    }

    fun full(kind: String, vararg parts: ByteArray): ByteArray = box(kind, ByteArray(4), *parts)

    fun words(vararg values: Long): ByteArray = values.fold(ByteBuffer.allocate(values.size * 4)) { buffer, value -> buffer.putInt(value.toInt()) }.array()

    fun text(value: String): ByteArray = value.toByteArray(Charsets.ISO_8859_1)

    /** One track: its handler, its samples' sizes, how many samples each chunk holds, and its sample entry. */
    class Track(val handler: String, val sizes: List<Int>, val perChunk: List<Int>, val entry: ByteArray, val long: Boolean = false) {

        init {
            require(perChunk.sum() == sizes.size) { "every sample in a chunk" }
        }

        fun chunkLengths(): List<Int> {
            var at = 0

            return perChunk.map { count -> sizes.subList(at, at + count).sum().also { at += count } }
        }

        fun trak(offsets: List<Long>, extraInTrak: ByteArray = ByteArray(0), extraInSamples: ByteArray = ByteArray(0)): ByteArray {
            val stsc = full("stsc", words(perChunk.size.toLong()), *perChunk.mapIndexed { i, n -> words(i + 1L, n.toLong(), 1) }.toTypedArray())
            val stsz = full("stsz", words(0, sizes.size.toLong()), *sizes.map { words(it.toLong()) }.toTypedArray())
            val stco = if (long) {
                full("co64", words(offsets.size.toLong()), *offsets.map { ByteBuffer.allocate(8).putLong(it).array() }.toTypedArray())
            } else {
                full("stco", words(offsets.size.toLong()), *offsets.map { words(it) }.toTypedArray())
            }
            val stbl = box("stbl", full("stsd", words(1), entry), full("stts", words(0)), stsc, stsz, stco, extraInSamples)
            val header = if (handler == "vide") full("vmhd", ByteArray(8)) else full("smhd", ByteArray(4))
            val dinf = box("dinf", full("dref", words(1), box("url ", words(1))))
            val minf = box("minf", header, dinf, stbl)
            val mdia = box("mdia", full("mdhd", ByteArray(20)), full("hdlr", ByteArray(4), text(handler), ByteArray(12), text("Handler\u0000")), minf)

            return box("trak", full("tkhd", ByteArray(80)), mdia, extraInTrak)
        }
    }

    fun picture(kind: String = "avc1", vararg extras: ByteArray): ByteArray =
        box(kind, ByteArray(78), box(if (kind.startsWith("h")) "hvcC" else "avcC", ByteArray(6)), *extras)

    fun sound(kind: String = "mp4a", version: Int = 0): ByteArray =
        box(kind, ByteArray(8), ByteBuffer.allocate(2).putShort(version.toShort()).array(), ByteArray(18), full("esds", ByteArray(10)))

    /**
     * A whole file: the tracks' chunks interleaved in the media data with
     * `gap` bytes between them, the movie after it or before it.
     */
    fun video(
        tracks: List<Track>,
        moovFirst: Boolean = false,
        gap: Int = 0,
        brand: String = "mp42",
        topBefore: ByteArray = ByteArray(0),
        moovExtra: ByteArray = ByteArray(0),
        trakExtra: ByteArray = ByteArray(0),
        samplesExtra: ByteArray = ByteArray(0),
        after: ByteArray = ByteArray(0),
    ): ByteArray {
        val ftyp = box("ftyp", text(brand), words(0), text("isom"), text("ZZZZ"))

        fun moov(offsets: List<List<Long>>): ByteArray =
            box("moov", full("mvhd", ByteArray(96)), *tracks.mapIndexed { i, t -> t.trak(offsets[i], trakExtra, samplesExtra) }.toTypedArray(), moovExtra)

        val order = tracks.indices.flatMap { t -> tracks[t].chunkLengths().indices.map { c -> t to c } }.sortedBy { it.second }
        val placeholder = moov(tracks.map { t -> t.chunkLengths().map { 0L } })
        val dataStart = ftyp.size + topBefore.size + (if (moovFirst) placeholder.size else 0) + 8
        val offsets = tracks.map { t -> MutableList(t.chunkLengths().size) { 0L } }
        val data = ByteArrayOutputStream()

        order.forEach { (t, c) ->
            offsets[t][c] = dataStart + data.size().toLong()
            data.write(ByteArray(tracks[t].chunkLengths()[c]) { (t * 31 + c).toByte() })
            data.write(ByteArray(gap) { 0x55 })
        }

        val mdat = box("mdat", data.toByteArray())
        val movie = moov(offsets)

        return if (moovFirst) ftyp + topBefore + movie + mdat + after else ftyp + topBefore + mdat + movie + after
    }

    class Source(private val bytes: ByteArray) : MediaBytes {

        override val size: Long = bytes.size.toLong()

        override fun read(offset: Long, length: Int): ByteArray = bytes.copyOfRange(offset.toInt(), offset.toInt() + length)
    }

    fun stripped(file: ByteArray): ByteArray {
        val out = ByteArrayOutputStream()

        Mp4Stripper(Source(file)).strip().write(Source(file), 1_000) { out.write(it) }

        return out.toByteArray()
    }
}
