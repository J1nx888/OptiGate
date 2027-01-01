package org.optigate.app.device

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import java.io.IOException
import java.io.InputStream
import java.nio.ByteBuffer
import org.optigate.app.core.CloserLook
import org.optigate.app.core.CloserPieces
import org.optigate.app.core.Detail
import org.optigate.app.core.OutgoingPhoto
import org.optigate.app.core.PhotoFinder
import org.optigate.app.core.PhotoVerdict
import org.optigate.app.core.PictureWords
import org.optigate.app.core.PlainPhoto
import org.optigate.app.core.UploadCheck
import org.optigate.app.core.FileHead
import org.optigate.app.core.FoundItem
import org.optigate.app.core.HiddenFile
import org.optigate.app.core.NudityScores
import org.optigate.app.core.ScannedPhoto
import org.optigate.app.core.TextTiles
import org.optigate.app.core.Verdict
import org.optigate.app.core.VerdictRule

/**
 * Checks found photos (internal #534, design note 4.3): each read once into
 * memory, its kind told from its first bytes, its keyed hash taken, then
 * decoded there and scored, the nudity models first; both of them agreeing
 * ends it, but for its words (PictureReader). Nothing is written here: no
 * copy, no cache, no thumbnail. A photo that may be sent (UploadCheck) is handed on from that same read,
 * stripped and scored again. A file checked before (`known`, by its keyed
 * hash) isn't scored again. The models are opened, each through its
 * check, for one run and closed after; videos are checked through them
 * too (`videos`, step 4b).
 */
class SafetyScanner(
    private val context: Context,
    private val index: MediaIndex,
    private val hidden: HiddenMedia,
    private val check: ModelCheck,
    private val hash: ContentHash,
    private val decoder: PhotoDecoder,
    private val rule: VerdictRule,
    private val uploads: UploadCheck,
    private val reader: PictureReader?,
    private val closer: CloserLook,
    private val known: (String) -> Boolean,
) : PictureModels, AutoCloseable {

    private val upright = UprightPhoto(decoder)

    private val uprightInDetail = UprightPhoto(PhotoDecoder(PhotoDecoder.OWN_DETAIL))

    sealed interface Result {

        /** Checked: its hash, so a copy found later isn't checked again, the verdict, and the photo if it may be sent. */
        class Checked(val contentHash: String, val verdict: Verdict, val photo: OutgoingPhoto?) : Result {

            init {
                require(photo == null || photo.flag == verdict) { "a photo is sent only for its own verdict" }
            }
        }

        /** Checked before: a copy, or the setup scan finding a photo already checked as new (slice 3e). */
        object Known : Result

        /** A video, after all: it waits for the video check (step 4). */
        object Video : Result

        /** Neither image nor video: not a photo to check. */
        object NotMedia : Result

        /** An image that can't be decoded, or too large to read: it can't be checked. */
        object Unreadable : Result

        /** Gone, or not readable or checkable now: the next look says which. */
        object Missing : Result
    }

    private val open = mutableListOf<OnnxModel>()

    private var nudity: Pair<NsfwClassifier, NudityDetector>? = null

    private var scenes: SceneScorer? = null

    /** Opens the picture models through their checks; false, with nothing open, when one fails. */
    fun start(): Boolean {
        val opened = MODELS.map { check.open(it) }

        opened.mapNotNullTo(open) { it.model }

        if (opened.any { it.model == null }) {
            close()
            return false
        }

        nudity = NsfwClassifier(open[MARQO_INDEX]) to NudityDetector(open[NUDENET_INDEX])
        scenes = SceneScorer(open[SIGLIP_INDEX], check.prompts())

        reader?.start()

        return true
    }

    /**
     * One too large for the phone's memory can't be checked; it must not end
     * the app, which would meet it again. One a model failed on goes on waiting.
     */
    fun scan(item: FoundItem): Result =
        try {
            checked(item)
        } catch (e: OutOfMemoryError) {
            Result.Unreadable
        } catch (e: ModelFailed) {
            Result.Missing
        }

    private fun checked(item: FoundItem): Result {
        if (index.uri(item.key, VIDEO) != null) {
            return Result.Video
        }

        if (item.sizeBytes > MAX_BYTES) {
            return Result.Unreadable
        }

        val bytes = try {
            read(item)
        } catch (e: IOException) {
            return Result.Missing
        } catch (e: SecurityException) {
            return Result.Missing
        }

        when (FileHead(bytes.copyOf(minOf(bytes.size, FileHead.LENGTH))).kind) {
            FileHead.Kind.VIDEO -> return Result.Video
            FileHead.Kind.OTHER -> return Result.NotMedia
            FileHead.Kind.IMAGE -> Unit
        }

        val contentHash = hash.of(bytes)

        if (known(contentHash)) {
            return Result.Known
        }

        var width = 0
        var height = 0
        var animated = false

        val bitmap = try {
            decoder.decode(ImageDecoder.createSource(ByteBuffer.wrap(bytes))) { info ->
                width = info.size.width
                height = info.size.height
                animated = info.isAnimated
            }
        } catch (e: IOException) {
            return Result.Unreadable
        }

        val photo = ScannedPhoto(item, width, height, contentHash)

        val judged = judged(photo, bitmap, animated)

        val worded = PhotoVerdict(rule.withWords(judged.verdict, photo, reader?.words(bytes)), judged.sendable)

        val decision = uploads.of(worded, bytes, again(photo))

        return Result.Checked(contentHash, decision.verdict, decision.photo)
    }

    /**
     * In every way it can be seen. A blank view shows nothing to judge,
     * except an animated picture's: only its first frame is decoded.
     */
    private fun judged(photo: ScannedPhoto, bitmap: Bitmap, animated: Boolean): PhotoVerdict {
        val views = SeeThrough(bitmap).views()

        return try {
            val shown = if (animated) views else views.filterNot { Detail(ArgbPixels(it).read()).none() }

            rule.of(photo, shown.map(::nudity), shown.asSequence().map(::scenes))
        } finally {
            (views + bitmap).forEach { it.recycle() }
        }
    }

    override fun nudity(view: Bitmap): NudityScores {
        val (marqo, nudenet) = checkNotNull(nudity) { NOT_STARTED }

        return NudityScores(unit(marqo.nsfw(marqo.prepare(view))), unit(nudenet.explicit(nudenet.prepare(view))))
    }

    override fun scenes(view: Bitmap): Map<String, Float> {
        val scorer = checkNotNull(scenes) { NOT_STARTED }

        return scorer.shares(scorer.prepare(view))
    }

    override fun words(picture: Bitmap): PictureWords? = reader?.words(picture)

    /** The videos' check, through these models, once started (step 4b). */
    fun videos(): VideoScanner {
        val files = VideoFiles(context, index, hidden)

        return VideoScanner({ files.stream(it).use(hash::of) }, { item -> VideoDecoder.open { files.source(item, it) } }, rule, known, this)
    }

    /** The stripped photo, scored as a parent will see it. */
    private fun again(scanned: ScannedPhoto) = object : UploadCheck.Again {

        override fun shown(photo: PlainPhoto): PhotoVerdict? = seen(photo, upright)?.let { judged(scanned, it, STILL) }

        override fun closely(photo: PlainPhoto, first: Verdict.OtherFlag): Verdict? = closerVerdict(scanned, photo, first)
    }

    private fun closerVerdict(photo: ScannedPhoto, plain: PlainPhoto, first: Verdict.OtherFlag): Verdict? {
        if (!CloserPieces.fit(photo.width, photo.height)) {
            return null
        }

        val whole = seen(plain, upright) ?: return null
        val picture = seen(plain, uprightInDetail) ?: return null

        return try {
            closer(first, photo, whole, picture) { wordsAgain(plain, photo) }
        } finally {
            whole.recycle()
            picture.recycle()
        }
    }

    /** A video frame's own picture is its detail; its words were just read from it. */
    override fun closely(first: Verdict.OtherFlag, photo: ScannedPhoto, whole: Bitmap, picture: Bitmap): Verdict? =
        if (CloserPieces.fit(picture.width, picture.height)) closer(first, photo, whole, picture) { first.record.words } else null

    private fun closer(first: Verdict.OtherFlag, photo: ScannedPhoto, whole: Bitmap, picture: Bitmap, words: () -> PictureWords?): Verdict? {
        val photos = PhotoFinder(ArgbPixels(picture).read(), picture.width, picture.height).find()

        return CloserPieces.of(picture.width, picture.height, photos)?.let { pieces ->
            closer.verdict(first, photo, CloserScores(whole, picture, pieces, ::nudity).each(), words)
        }
    }

    private fun wordsAgain(plain: PlainPhoto, photo: ScannedPhoto): PictureWords? {
        val longest = maxOf(photo.width, photo.height) * TextTiles.scale(photo.width, photo.height)

        return seen(plain, UprightPhoto(PhotoDecoder(longest.toInt())))?.let { reader?.words(it) }
    }

    /** Null when it can't be decoded or is see-through. */
    private fun seen(plain: PlainPhoto, decoder: UprightPhoto): Bitmap? =
        try {
            decoder.decode(plain)
        } catch (e: IOException) {
            null
        }

    override fun close() {
        open.forEach { it.close() }
        open.clear()
        reader?.close()
        nudity = null
        scenes = null
    }

    private fun read(item: FoundItem): ByteArray {
        val stream: InputStream = HiddenFile.pathOf(item.key)?.let { hidden.file(it).inputStream() }
            ?: index.uri(item.key, IMAGES)?.let { context.contentResolver.openInputStream(it) }
            ?: throw IOException("no file for ${item.source.key} item")

        return stream.use { it.readBytes() }
    }

    /** A model's score, kept to 0..1 against rounding at the edges. */
    private fun unit(score: Float): Float = score.coerceIn(0f, 1f)

    companion object {
        /** What judges how a picture looks, in the order they are opened. The models for words aren't among them. */
        val MODELS = setOf("marqo", "nudenet", "siglip")

        private const val NOT_STARTED = "the scanner wasn't started"
        private const val MARQO_INDEX = 0
        private const val NUDENET_INDEX = 1
        private const val SIGLIP_INDEX = 2
        private const val IMAGES = "images"
        private const val VIDEO = "video"

        /** A photo that may be sent is never animated: the strippers refuse it. */
        private const val STILL = false

        /** Larger than any phone photo; held in memory only for its check. */
        private const val MAX_BYTES = 64 * 1024 * 1024
    }
}
