package org.optigate.app.core

import java.nio.ByteBuffer

/**
 * Where one track's chunks lie in the file and how long each is, from its
 * sample tables (internal #534 step 4c): `stsc` says how many samples each chunk
 * holds, `stsz` how long each sample is, `stco` or `co64` where each chunk
 * starts. The same reading as the box's (dashboard/services/plain_video.py
 * SampleMap). `moved` writes the offsets table again for chunks moved.
 */
class ChunkTable(stsc: IsoBox, stsz: IsoBox, private val offsets: IsoBox) {

    private val wide = offsets.kind == LONG_OFFSETS

    private val width = if (wide) LONG_BYTES else IsoBox.WORD

    private val runs = runs(stsc)

    private val sizes = sizes(stsz)

    private val starts = starts()

    /** Each chunk's place in the file and its length, in the table's order. */
    val chunks: List<Chunk> = chunks()

    /** The offsets table with each chunk at its place in `to`, same order, same width. */
    fun moved(to: List<Long>): IsoBox {
        require(to.size == chunks.size) { "a place for every chunk" }

        val buffer = ByteBuffer.allocate(TABLE_HEAD + to.size * width)

        buffer.put(offsets.payload, 0, FULL_BOX).putInt(to.size)
        to.forEach { if (wide) buffer.putLong(it) else buffer.putInt(it.toInt()) }

        return IsoBox(offsets.kind, buffer.array())
    }

    private fun chunks(): List<Chunk> {
        val chunks = mutableListOf<Chunk>()
        var sample = 0

        starts.forEachIndexed { index, start ->
            var length = 0L

            repeat(samplesIn(index + 1)) {
                if (sample == sizes.size) {
                    throw NotPlain("a chunk lists more samples than the track has")
                }

                length += sizes[sample]
                sample += 1
            }

            chunks.add(Chunk(start, length))
        }

        if (sample != sizes.size) {
            throw NotPlain("the track has samples in no chunk")
        }

        return chunks
    }

    private fun samplesIn(chunk: Int): Int = runs.lastOrNull { it.first <= chunk }?.second ?: 0

    private fun runs(stsc: IsoBox): List<Pair<Int, Int>> {
        val count = entries(stsc, RUN_BYTES)
        val runs = (0 until count).map { stsc.word(TABLE_HEAD + it * RUN_BYTES).toInt() to stsc.word(TABLE_HEAD + it * RUN_BYTES + IsoBox.WORD).toInt() }
        val firsts = runs.map { it.first }

        if (runs.isEmpty() || firsts.first() != 1 || firsts != firsts.toSortedSet().toList()) {
            throw NotPlain("the chunks' sample counts are out of order")
        }

        return runs
    }

    private fun sizes(stsz: IsoBox): List<Long> {
        val fixed = stsz.word(FULL_BOX)
        val count = stsz.word(FULL_BOX + IsoBox.WORD)

        if (count !in 1..MOST_SAMPLES) {
            throw NotPlain("a track with no samples, or too many")
        }

        val listed = stsz.payload.size - SIZES_HEAD

        if (fixed > 0) {
            if (listed != 0) throw NotPlain("a sample size table longer than it says")

            return List(count.toInt()) { fixed }
        }

        if (listed.toLong() != count * IsoBox.WORD) {
            throw NotPlain("a sample size table longer or shorter than it says")
        }

        val sizes = List(count.toInt()) { stsz.word(SIZES_HEAD + it * IsoBox.WORD) }

        if (sizes.any { it == 0L }) {
            throw NotPlain("an empty sample")
        }

        return sizes
    }

    private fun starts(): List<Long> {
        val count = entries(offsets, width)
        val buffer = ByteBuffer.wrap(offsets.payload)

        return List(count) { if (wide) buffer.getLong(TABLE_HEAD + it * width) else offsets.word(TABLE_HEAD + it * width) }
    }

    /** How many entries of `width` bytes a table lists, exactly as many as it holds. */
    private fun entries(table: IsoBox, width: Int): Int {
        val count = table.word(FULL_BOX)

        if (count > MOST_SAMPLES || table.payload.size.toLong() != TABLE_HEAD + count * width) {
            throw NotPlain("a table longer or shorter than it says")
        }

        return count.toInt()
    }

    /** A run of samples, one after another in the file. */
    class Chunk(val start: Long, val length: Long) {

        val end: Long = start + length
    }

    companion object {
        const val LONG_OFFSETS = "co64"
        private const val FULL_BOX = 4
        private const val TABLE_HEAD = FULL_BOX + IsoBox.WORD
        private const val SIZES_HEAD = FULL_BOX + 2 * IsoBox.WORD
        private const val RUN_BYTES = 3 * IsoBox.WORD
        private const val LONG_BYTES = 8
        private const val MOST_SAMPLES = 5_000_000L
    }
}
