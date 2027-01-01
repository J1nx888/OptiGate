package org.optigate.app.core

import java.nio.ByteBuffer

/** A file read a range at a time: a video is never held whole (internal #534 step 4c). */
interface MediaBytes {

    val size: Long

    fun read(offset: Long, length: Int): ByteArray
}

/**
 * One video without its metadata (internal #534 step 4c, design note 13): an
 * MP4, MOV or 3GP file rebuilt from a list of what is kept, the same list
 * the box checks (dashboard/services/plain_video.py). The file type keeps
 * only known brands; the movie keeps its header and two tracks, the one
 * picture track (H.264 or HEVC) and the first plain AAC sound track, with
 * only the boxes they need: `udta` (where the place is), `meta`, `uuid`,
 * `free`, other tracks and anything after the last box, Samsung's trailer
 * included, are left out. The kept tracks' chunks are copied unchanged,
 * one after another, and the chunk offsets written again for where they
 * now are. Anything the walk doesn't know where it can't be left out, or a
 * second picture track, makes it not plain. Used once.
 */
class Mp4Stripper(private val source: MediaBytes) {

    fun strip(): StrippedVideo {
        val top = TopLevel(source).boxes()
        val fileType = fileType(top.fileType)
        val movie = top.movie

        if (movie.payloadSize > MOST_MOVIE_BYTES) {
            throw NotPlain("a movie box too large")
        }

        val moov = IsoBox(MOVIE, source.read(movie.payloadStart, movie.payloadSize.toInt()))
        val children = moov.children()
        val header = children.singleOrNull { it.kind == MOVIE_HEADER } ?: throw NotPlain("a movie without one header")
        val tracks = tracks(children.filter { it.kind == TRACK })
        val media = top.media

        val chunks = tracks.flatMap { track -> track.table.chunks }.sortedBy { it.start }
        var previousEnd = media.payloadStart

        chunks.forEach {
            if (it.start < previousEnd || it.end > media.end) {
                throw NotPlain("a chunk outside the media data, or over another")
            }

            previousEnd = it.end
        }

        val dataBytes = chunks.sumOf { it.length }
        val placed = layout(fileType, header, tracks, chunks, dataBytes)

        return StrippedVideo(placed, chunks.map { it.start to it.length }, dataBytes)
    }

    /** The head of the new file: the file type, the movie with every chunk at its new place, and the media data's header. */
    private fun layout(fileType: IsoBox, header: IsoBox, tracks: List<PlainTrack>, chunks: List<ChunkTable.Chunk>, dataBytes: Long): ByteArray {
        val unplaced = movie(header, tracks) { track -> track.table.chunks.map { it.start } }
        val dataStart = fileType.bytes().size.toLong() + unplaced.bytes().size + IsoHeader.SHORT_BYTES
        val placedAt = HashMap<ChunkTable.Chunk, Long>()
        var at = dataStart

        chunks.forEach {
            placedAt[it] = at
            at += it.length
        }

        val placed = movie(header, tracks) { track -> track.table.chunks.map { checkNotNull(placedAt[it]) } }
        val mediaSize = IsoHeader.SHORT_BYTES + dataBytes

        if (mediaSize > MOST_SHORT_SIZE) {
            throw NotPlain("media data too large")
        }

        return fileType.bytes() + placed.bytes() + ByteBuffer.allocate(IsoHeader.SHORT_BYTES).putInt(mediaSize.toInt()).put(MEDIA.toByteArray(Charsets.ISO_8859_1)).array()
    }

    private fun movie(header: IsoBox, tracks: List<PlainTrack>, offsets: (PlainTrack) -> List<Long>): IsoBox =
        IsoBox.of(MOVIE, listOf(header) + tracks.map { it.rebuilt(offsets(it)) })

    /** Only known brands, so nothing rides in the list. */
    private fun fileType(ftyp: IsoBox): IsoBox {
        if (ftyp.payload.size < 2 * IsoBox.WORD || ftyp.payload.size % IsoBox.WORD != 0) {
            throw NotPlain("an unknown file type")
        }

        val brands = (0 until ftyp.payload.size / IsoBox.WORD).map { String(ftyp.payload, it * IsoBox.WORD, IsoBox.WORD, Charsets.ISO_8859_1) }
        val major = brands.first()

        if (major !in BRANDS) {
            throw NotPlain("an unknown file type")
        }

        val compatible = brands.drop(2).filter { it in BRANDS }
        val payload = ByteBuffer.allocate((2 + compatible.size) * IsoBox.WORD)

        payload.put(major.toByteArray(Charsets.ISO_8859_1)).putInt(NO_VERSION)
        compatible.forEach { payload.put(it.toByteArray(Charsets.ISO_8859_1)) }

        return IsoBox(FILE_TYPE, payload.array())
    }

    /** The one picture track, and the first sound track that is plain AAC. */
    private fun tracks(traks: List<IsoBox>): List<PlainTrack> {
        val read = traks.map { PlainTrack.handler(it) to it }
        val pictures = read.filter { it.first == PlainTrack.VIDEO }

        if (pictures.size != 1) {
            throw NotPlain("not one picture track")
        }

        val sound = read.filter { it.first == PlainTrack.SOUND }.firstNotNullOfOrNull { PlainTrack.soundOrNull(it.second) }

        return listOfNotNull(PlainTrack(pictures.single().second, video = true), sound)
    }

    /** The top-level boxes: one file type first, one movie, one media data; others left out, and what follows the last box. */
    private class TopLevel(private val source: MediaBytes) {

        lateinit var fileType: IsoBox

        lateinit var movie: IsoHeader

        lateinit var media: IsoHeader

        fun boxes(): TopLevel {
            var at = 0L
            val seen = mutableListOf<String>()

            while (at < source.size) {
                val header = try {
                    IsoHeader.parse(source.read(at, minOf(IsoHeader.MOST_BYTES.toLong(), source.size - at).toInt()), at, source.size)
                } catch (e: NotPlain) {
                    if (seen.containsAll(NEEDED)) break else throw e
                }

                take(header, seen)
                at = header.end
            }

            if (!seen.containsAll(NEEDED)) {
                throw NotPlain("not one file type, one movie and one media data box")
            }

            return this
        }

        private fun take(header: IsoHeader, seen: MutableList<String>) {
            if (header.kind in NEEDED && header.kind in seen) {
                throw NotPlain("more than one ${header.kind} box")
            }

            if (seen.isEmpty() && header.kind != FILE_TYPE) {
                throw NotPlain("a video starts with its file type")
            }

            when (header.kind) {
                FILE_TYPE -> fileType = IsoBox(FILE_TYPE, source.read(header.payloadStart, header.payloadSize.toInt()))
                MOVIE -> movie = header
                MEDIA -> media = header
                in REFUSED -> throw NotPlain("a ${header.kind} box: a video in fragments")
            }

            seen.add(header.kind)
        }
    }

    companion object {
        const val FILE_TYPE = "ftyp"
        const val MOVIE = "moov"
        const val MEDIA = "mdat"
        const val MOVIE_HEADER = "mvhd"
        const val TRACK = "trak"
        private const val NO_VERSION = 0
        private const val MOST_MOVIE_BYTES = 16L * 1024 * 1024
        private const val MOST_SHORT_SIZE = (1L shl Integer.SIZE) - 1

        private val NEEDED = listOf(FILE_TYPE, MOVIE, MEDIA)
        private val REFUSED = setOf("moof", "mfra", "sidx")

        val BRANDS = setOf("isom", "iso2", "iso4", "iso5", "iso6", "mp41", "mp42", "avc1", "qt  ", "3gp4", "3gp5", "3gp6", "3g2a")
    }
}

/** The new file: its head in memory, then each kept chunk copied from the original, in order. */
class StrippedVideo(private val head: ByteArray, private val chunks: List<Pair<Long, Long>>, dataBytes: Long) {

    val size: Long = head.size + dataBytes

    /** Hands the new file on in pieces of at most `pieceBytes`. */
    fun write(source: MediaBytes, pieceBytes: Int, out: (ByteArray) -> Unit) {
        for (start in head.indices step pieceBytes) {
            out(head.copyOfRange(start, minOf(head.size, start + pieceBytes)))
        }

        chunks.forEach { (start, length) ->
            var done = 0L

            while (done < length) {
                val take = minOf(pieceBytes.toLong(), length - done).toInt()

                out(source.read(start + done, take))
                done += take
            }
        }
    }
}
