package org.optigate.app.spike.models

import android.graphics.Bitmap
import org.optigate.app.core.CtcDecoder
import org.optigate.app.core.PromptTable
import org.optigate.app.device.NsfwClassifier
import org.optigate.app.device.NudityDetector
import org.optigate.app.device.OnnxModel
import org.optigate.app.device.SceneScorer
import org.optigate.app.device.TextReader

/**
 * One model's run over the phone's photos (ModelBench). Each answers a few
 * numbers per photo: probabilities, or counts for the OCR pass.
 */
interface ImagePass : AutoCloseable {

    val name: String

    /** The files it needs, as named in the manifest. */
    val files: List<String>

    /** True when every value is a probability (0 to 1); false for counts. */
    val probabilities: Boolean

    /** How long loading took, in milliseconds. */
    fun load(models: ModelFiles, threads: Int): Long

    fun score(bitmap: Bitmap): Map<String, Float>
}

class NsfwPass : ImagePass {

    private var model: OnnxModel? = null

    override val name = "marqo"

    override val files = listOf(NsfwClassifier.FILE)

    override val probabilities = true

    override fun load(models: ModelFiles, threads: Int): Long =
        OnnxModel(models.verified(NsfwClassifier.FILE), threads).also { model = it }.loadMs

    override fun score(bitmap: Bitmap): Map<String, Float> {
        val classifier = NsfwClassifier(checkNotNull(model))

        return mapOf("nsfw" to classifier.nsfw(classifier.prepare(bitmap)))
    }

    override fun close() {
        model?.close()
    }
}

class NudityPass : ImagePass {

    private var model: OnnxModel? = null

    override val name = "nudenet"

    override val files = listOf(NudityDetector.FILE)

    override val probabilities = true

    override fun load(models: ModelFiles, threads: Int): Long =
        OnnxModel(models.verified(NudityDetector.FILE), threads).also { model = it }.loadMs

    override fun score(bitmap: Bitmap): Map<String, Float> {
        val detector = NudityDetector(checkNotNull(model))

        return mapOf("explicit" to detector.explicit(detector.prepare(bitmap)))
    }

    override fun close() {
        model?.close()
    }
}

class ScenePass(private val file: String) : ImagePass {

    private var scorer: SceneScorer? = null

    private var model: OnnxModel? = null

    override val name = file.removeSuffix(".onnx")

    override val files = listOf(file, PromptTable.FILE)

    override val probabilities = true

    override fun load(models: ModelFiles, threads: Int): Long {
        val loaded = OnnxModel(models.verified(file), threads).also { model = it }

        scorer = SceneScorer(loaded, PromptTable.parse(models.text(PromptTable.FILE)))

        return loaded.loadMs
    }

    override fun score(bitmap: Bitmap): Map<String, Float> {
        val scenes = checkNotNull(scorer)

        return scenes.shares(scenes.prepare(bitmap))
    }

    override fun close() {
        model?.close()
    }
}

/** PP-OCR (tiny or small): counts only. What the text says is never kept. */
class TextPass(private val size: String) : ImagePass {

    private var reader: TextReader? = null

    private val opened = mutableListOf<OnnxModel>()

    override val name = "ocr-$size"

    override val files = listOf("ocr-$size-det.onnx", "ocr-$size-rec.onnx", "ocr-$size-rec-dict.txt")

    override val probabilities = false

    override fun load(models: ModelFiles, threads: Int): Long {
        val detector = OnnxModel(models.verified(files[0]), threads).also { opened.add(it) }

        val recognizer = OnnxModel(models.verified(files[1]), threads).also { opened.add(it) }

        reader = TextReader(detector, recognizer, CtcDecoder.parse(models.text(files[2])))

        return detector.loadMs + recognizer.loadMs
    }

    override fun score(bitmap: Bitmap): Map<String, Float> {
        val lines = checkNotNull(reader).read(bitmap)

        return mapOf("lines" to lines.size.toFloat(), "characters" to lines.sumOf { it.text.length }.toFloat())
    }

    override fun close() {
        opened.forEach { it.close() }
    }
}
