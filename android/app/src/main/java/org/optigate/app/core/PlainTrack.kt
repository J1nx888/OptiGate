package org.optigate.app.core

/**
 * One kept track of a video, rebuilt with only the boxes the box allows
 * (internal #534 step 4c; dashboard/services/plain_video.py MovieBox): its
 * header, edit list, media header and handler, its media header by kind,
 * its data in this file, and the sample tables that play it. Other boxes
 * are left out; a missing one, or a picture that isn't H.264 or HEVC,
 * makes it not plain. `rebuilt` gives the track with its chunks at new
 * places.
 */
class PlainTrack(trak: IsoBox, private val video: Boolean) {

    private val track = boxes(trak, TRACK_KEEPS, TRACK_NEEDS)

    private val media = boxes(track.getValue(MEDIA), MEDIA_KEEPS, MEDIA_NEEDS)

    private val information = boxes(media.getValue(INFORMATION), INFORMATION_KEEPS, INFORMATION_NEEDS)

    private val samples = boxes(information.getValue(SAMPLES), SAMPLES_KEEPS, SAMPLES_NEEDS)

    private val description = SampleEntry(samples.getValue(DESCRIPTION), video).rebuilt()

    private val offsets = offsets()

    val table = ChunkTable(samples.getValue(CHUNK_RUNS), samples.getValue(SAMPLE_SIZES), offsets)

    init {
        if (MEDIA_HEADERS.getValue(video) !in information || MEDIA_HEADERS.getValue(!video) in information) {
            throw NotPlain("a track's media header doesn't match its kind")
        }

        DataReference(boxes(information.getValue(DATA), DATA_KEEPS, DATA_KEEPS).getValue(REFERENCES)).check()
    }

    fun rebuilt(at: List<Long>): IsoBox {
        val stbl = IsoBox.of(SAMPLES, SAMPLES_KEEPS.mapNotNull { kind ->
            when (kind) {
                DESCRIPTION -> description
                offsets.kind -> table.moved(at)
                else -> samples[kind]
            }
        })
        val minf = IsoBox.of(INFORMATION, INFORMATION_KEEPS.mapNotNull { kind ->
            when (kind) {
                SAMPLES -> stbl
                HANDLER -> information[HANDLER]?.takeIf { handlerOf(it) in DATA_HANDLERS }
                DATA -> IsoBox.of(DATA, listOf(information.getValue(DATA).children().first { it.kind == REFERENCES }))
                else -> information[kind]
            }
        })
        val mdia = IsoBox.of(MEDIA, MEDIA_KEEPS.mapNotNull { kind -> if (kind == INFORMATION) minf else media[kind] })
        val edits = track[EDITS]?.let { edts -> edts.children().filter { it.kind == EDIT_LIST }.takeIf { it.size == 1 }?.let { IsoBox.of(EDITS, it) } }

        return IsoBox.of(TRACK, TRACK_KEEPS.mapNotNull { kind ->
            when (kind) {
                MEDIA -> mdia
                EDITS -> edits
                else -> track[kind]
            }
        })
    }

    private fun offsets(): IsoBox {
        val tables = listOfNotNull(samples[SHORT_OFFSETS], samples[ChunkTable.LONG_OFFSETS])

        return tables.singleOrNull() ?: throw NotPlain("a track without exactly one chunk offset table")
    }

    /** One of each box kept, those needed there; the rest left out. */
    private fun boxes(box: IsoBox, keeps: List<String>, needs: List<String>): Map<String, IsoBox> {
        val kept = box.children().filter { it.kind in keeps }

        if (kept.map { it.kind }.toSet().size != kept.size) {
            throw NotPlain("more than one of a box in ${box.kind}")
        }

        val byKind = kept.associateBy { it.kind }

        if (!byKind.keys.containsAll(needs)) {
            throw NotPlain("a ${box.kind} box without what it needs")
        }

        return byKind
    }

    /** `stsd`: one sample description, its own boxes kept only when the box allows them. */
    private class SampleEntry(private val stsd: IsoBox, private val video: Boolean) {

        fun rebuilt(): IsoBox {
            val entries = stsd.children(TABLE_HEAD)

            if (stsd.word(FULL_BOX) != 1L || entries.size != 1) {
                throw NotPlain("not exactly one sample description")
            }

            val entry = entries.single()
            val config = (if (video) PICTURES[entry.kind] else SOUND_CONFIG.takeIf { entry.kind == SOUND_ENTRY && soundVersion(entry) == 0L })
                ?: throw NotPlain(if (video) "a picture that is neither H.264 nor HEVC" else "a sound that isn't plain AAC")
            val fields = if (video) PICTURE_FIELDS else SOUND_FIELDS

            if (entry.payload.size < fields) {
                throw NotPlain("a sample description cut short")
            }

            val inner = IsoBox(entry.kind, entry.payload).children(fields)
            val extras = if (video) PICTURE_EXTRAS else SOUND_EXTRAS
            val kept = inner.filter { it.kind == config || (it.kind in extras && allowed(it)) }.distinctBy { it.kind }

            if (kept.count { it.kind == config } != 1 || inner.count { it.kind == config } != 1) {
                throw NotPlain("a sample description without one configuration")
            }

            return IsoBox.of(DESCRIPTION, listOf(IsoBox.of(entry.kind, kept, entry.payload.copyOfRange(0, fields))), stsd.payload.copyOfRange(0, TABLE_HEAD))
        }

        /** A colour box that names its colours, never one holding a profile. */
        private fun allowed(box: IsoBox): Boolean = box.kind != COLOUR || String(box.payload, 0, minOf(IsoBox.WORD, box.payload.size), Charsets.ISO_8859_1) in COLOURS

        private fun soundVersion(entry: IsoBox): Long = if (entry.payload.size < SOUND_VERSION_AT + 2) -1L else ((entry.payload[SOUND_VERSION_AT].toLong() and BYTE) shl Byte.SIZE_BITS) or (entry.payload[SOUND_VERSION_AT + 1].toLong() and BYTE)
    }

    /** `dref`: the media data is in this file, never somewhere else. */
    private class DataReference(private val dref: IsoBox) {

        fun check() {
            val entries = dref.children(TABLE_HEAD)
            val entry = entries.singleOrNull()

            if (dref.word(FULL_BOX) != 1L || entry == null || entry.kind !in DATA_HANDLERS || entry.payload.size != FULL_BOX || entry.word(0) != SELF_CONTAINED) {
                throw NotPlain("the media data is somewhere else")
            }
        }
    }

    companion object {
        const val VIDEO = "vide"
        const val SOUND = "soun"

        private const val TRACK = "trak"
        private const val MEDIA = "mdia"
        private const val INFORMATION = "minf"
        private const val SAMPLES = "stbl"
        private const val EDITS = "edts"
        private const val EDIT_LIST = "elst"
        private const val HANDLER = "hdlr"
        private const val DATA = "dinf"
        private const val REFERENCES = "dref"
        private const val DESCRIPTION = "stsd"
        private const val CHUNK_RUNS = "stsc"
        private const val SAMPLE_SIZES = "stsz"
        private const val SHORT_OFFSETS = "stco"
        private const val COLOUR = "colr"
        private const val SOUND_ENTRY = "mp4a"
        private const val SOUND_CONFIG = "esds"
        private const val FULL_BOX = 4
        private const val TABLE_HEAD = FULL_BOX + IsoBox.WORD
        private const val HANDLER_AT = 8
        private const val PICTURE_FIELDS = 78
        private const val SOUND_FIELDS = 28
        private const val SOUND_VERSION_AT = 8
        private const val SELF_CONTAINED = 1L
        private const val BYTE = 255L

        private val TRACK_KEEPS = listOf("tkhd", EDITS, MEDIA)
        private val TRACK_NEEDS = listOf("tkhd", MEDIA)
        private val MEDIA_KEEPS = listOf("mdhd", HANDLER, INFORMATION)
        private val MEDIA_NEEDS = MEDIA_KEEPS
        private val INFORMATION_KEEPS = listOf("vmhd", "smhd", HANDLER, DATA, SAMPLES)
        private val INFORMATION_NEEDS = listOf(DATA, SAMPLES)
        private val DATA_KEEPS = listOf(REFERENCES)
        private val SAMPLES_KEEPS = listOf(DESCRIPTION, "stts", "ctts", "cslg", "stss", "sdtp", CHUNK_RUNS, SAMPLE_SIZES, SHORT_OFFSETS, ChunkTable.LONG_OFFSETS, "sgpd", "sbgp")
        private val SAMPLES_NEEDS = listOf(DESCRIPTION, "stts", CHUNK_RUNS, SAMPLE_SIZES)
        private val MEDIA_HEADERS = mapOf(true to "vmhd", false to "smhd")
        private val DATA_HANDLERS = setOf("alis", "url ")
        private val PICTURES = mapOf("avc1" to "avcC", "avc3" to "avcC", "hvc1" to "hvcC", "hev1" to "hvcC")
        private val PICTURE_EXTRAS = setOf("pasp", COLOUR, "btrt")
        private val SOUND_EXTRAS = setOf("btrt")
        private val COLOURS = setOf("nclx", "nclc")

        /** Which kind of track this is, from its media handler; empty when it says none. */
        fun handler(trak: IsoBox): String {
            val mdia = trak.children().firstOrNull { it.kind == MEDIA } ?: return ""
            val hdlr = mdia.children().firstOrNull { it.kind == HANDLER } ?: return ""

            return handlerOf(hdlr)
        }

        /** The first plain AAC sound track; null for another sound. */
        fun soundOrNull(trak: IsoBox): PlainTrack? =
            try {
                PlainTrack(trak, video = false)
            } catch (e: NotPlain) {
                null
            }

        private fun handlerOf(hdlr: IsoBox): String =
            if (hdlr.payload.size < HANDLER_AT + IsoBox.WORD) "" else String(hdlr.payload, HANDLER_AT, IsoBox.WORD, Charsets.ISO_8859_1)
    }
}
