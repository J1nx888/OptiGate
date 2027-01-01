package org.optigate.app.device

import android.graphics.Bitmap
import android.graphics.ImageDecoder
import java.io.IOException
import java.nio.ByteBuffer
import org.optigate.app.core.PictureWords
import org.optigate.app.core.ReadLine
import org.optigate.app.core.TextTiles
import org.optigate.app.core.WordJudge
import org.optigate.app.core.WordList

/**
 * Reads a picture's words and judges them (internal #534 slice 3c), in memory
 * only. The words never hold up the picture's own check: without the
 * models that read, or for a picture that can't be read, there are none;
 * without the abuse model the word list still judges.
 */
class PictureReader(
    private val check: ModelCheck,
    private val list: WordList,
    private val off: () -> Set<String>,
) : AutoCloseable {

    private val open = mutableListOf<OnnxModel>()

    private var reader: TextReader? = null

    private var judge: WordJudge? = null

    /** Opens the models through their checks; false, with nothing open, when one that reads fails. */
    fun start(): Boolean {
        val detector = opened(TextReader.DETECTOR)
        val recognizer = detector?.let { opened(TextReader.RECOGNIZER) }

        if (detector == null || recognizer == null) {
            close()
            return false
        }

        reader = TextReader(detector, recognizer, check.characters())

        val abuse = opened(ToxicTextScorer.NAME)?.let { ToxicTextScorer(it, check.tokenizer(ToxicTextScorer.NAME)) }
        judge = WordJudge(list, abuse?.let { it::toxic }, off())

        return true
    }

    /** Null when nothing was read, or it wasn't started. */
    fun words(bytes: ByteArray): PictureWords? = words { decode(bytes) }

    /** Of a picture decoded to TextTiles.scale, which this releases. */
    fun words(picture: Bitmap): PictureWords? = words { picture }

    private fun words(decoded: () -> Bitmap): PictureWords? {
        val reader = reader ?: return null
        val judge = judge ?: return null

        return try {
            judge.of(lines(decoded(), reader))
        } catch (e: IOException) {
            null
        } catch (e: ModelFailed) {
            null
        } catch (e: OutOfMemoryError) {
            null
        }
    }

    /** A see-through picture's words as both backgrounds show them. */
    private fun lines(bitmap: Bitmap, reader: TextReader): List<ReadLine> {
        val views = SeeThrough(bitmap).views()

        return try {
            views.map { reader.read(it) }.maxBy { lines -> lines.sumOf { it.text.length } }
        } finally {
            (views + bitmap).forEach { it.recycle() }
        }
    }

    private fun decode(bytes: ByteArray): Bitmap =
        ImageDecoder.decodeBitmap(ImageDecoder.createSource(ByteBuffer.wrap(bytes))) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE

            val scale = TextTiles.scale(info.size.width, info.size.height)

            decoder.setTargetSize(maxOf(1, (info.size.width * scale).toInt()), maxOf(1, (info.size.height * scale).toInt()))
        }

    private fun opened(model: String): OnnxModel? = check.open(model).model?.also { open.add(it) }

    override fun close() {
        open.forEach { it.close() }
        open.clear()
        reader = null
        judge = null
    }

    companion object {
        /** What reading needs; the abuse model only adds to it. */
        val MODELS = setOf(TextReader.DETECTOR, TextReader.RECOGNIZER)
    }
}
