package org.optigate.app.device

import org.optigate.app.core.ByteLevelBpe
import org.optigate.app.core.Golden
import org.optigate.app.core.PromptTable
import org.optigate.app.core.Scores

/**
 * A model's output on the fixed synthetic image (SyntheticImage), on this
 * phone's ONNX Runtime, against what it gave on the PC (golden.json): the
 * self-check every load passes before a model is used (design note 4.9).
 */
class GoldenCheck(private val golden: Golden) {

    /** How far a model's output is from the PC's, and how far it may be. */
    class Result(val largestDifference: Double, val tolerance: Double) {

        val passed: Boolean = largestDifference <= tolerance
    }

    fun marqo(model: OnnxModel): Result =
        compared(
            golden.values(MARQO, LOGITS),
            NsfwClassifier(model).logits(SyntheticImage.tensor(NsfwClassifier.SIZE, CENTRED)),
            FLOAT_TOLERANCE,
        )

    fun nudenet(model: OnnxModel): Result =
        compared(
            golden.values(NUDENET, CLASS_MAX),
            NudityDetector(model).labelMax(SyntheticImage.tensor(NudityDetector.SIZE, UNIT)),
            FLOAT_TOLERANCE,
        )

    /** `file`: which SigLIP image tower, 8-bit or full. */
    fun siglip(model: OnnxModel, prompts: PromptTable, file: String): Result =
        compared(
            golden.values(file, EMBEDDING),
            SceneScorer(model, prompts).embedding(SyntheticImage.tensor(SceneScorer.SIZE, CENTRED)),
            if (file == SceneScorer.QUANTIZED) QUANTIZED_TOLERANCE else FLOAT_TOLERANCE,
        )

    /** PP-OCR's detector: each row's mean text probability. */
    fun textDetector(model: OnnxModel): Result {
        val map = model.run(TextReader.INPUT, SyntheticImage.tensor(SIDE, SIDE, CENTRED), shape(SIDE, SIDE))

        return compared(
            golden.values(TextReader.DETECTOR, ROW_MEANS),
            map.asList().chunked(SIDE).map { it.average().toFloat() }.toFloatArray(),
            FLOAT_TOLERANCE,
        )
    }

    /** PP-OCR's recognizer: each step's highest class score. */
    fun textRecognizer(model: OnnxModel): Result {
        val line = SyntheticImage.tensor(SIDE, TextReader.LINE_HEIGHT, CENTRED)

        val scores = model.run(TextReader.INPUT, line, shape(SIDE, TextReader.LINE_HEIGHT))

        val classes = scores.size / model.lastShape[STEPS_DIMENSION].toInt()

        return compared(
            golden.values(TextReader.RECOGNIZER, STEP_MAX),
            scores.asList().chunked(classes).map { it.max() }.toFloatArray(),
            FLOAT_TOLERANCE,
        )
    }

    /** The text model's scores, and its tokenizer exactly as the original's. */
    fun hap(model: OnnxModel, tokenizer: ByteLevelBpe): Result {
        val cases = golden.hapCases()

        check(cases.isNotEmpty()) { "not in golden.json" }

        val scorer = ToxicTextScorer(model, tokenizer)

        val wrongTokens = cases.any { scorer.tokens(it.text) != it.ids }

        val largest = cases.maxOf { Scores.largestDifference(it.output, scorer.logits(it.ids)) }

        return Result(if (wrongTokens) Double.POSITIVE_INFINITY else largest, QUANTIZED_TOLERANCE)
    }

    /** The phone filter's embeddings (internal #535 step 7), and its tokenizer exactly as the original's. */
    fun signs(model: OnnxModel, tokenizer: ByteLevelBpe): Result {
        val cases = golden.signsCases()

        check(cases.isNotEmpty()) { "not in golden.json" }

        val embedder = TextEmbedder(model, tokenizer)

        val wrongTokens = cases.any { embedder.tokens(it.text) != it.ids }

        val largest = cases.maxOf { Scores.largestDifference(it.output, embedder.embedding(it.ids)) }

        return Result(if (wrongTokens) Double.POSITIVE_INFINITY else largest, QUANTIZED_TOLERANCE)
    }

    private fun shape(width: Int, height: Int): LongArray =
        longArrayOf(OnnxModel.BATCH, PixelTensor.CHANNELS.toLong(), height.toLong(), width.toLong())

    private fun compared(expected: List<Double>?, actual: FloatArray, tolerance: Double): Result {
        checkNotNull(expected) { "not in golden.json" }

        return Result(Scores.largestDifference(expected, actual), tolerance)
    }

    companion object {
        const val FLOAT_TOLERANCE = 1e-3

        /** 8-bit kernels differ between the PC's CPU and the phone's. */
        const val QUANTIZED_TOLERANCE = 2e-2

        private const val CENTRED = true
        private const val UNIT = false
        private const val MARQO = "marqo"
        private const val NUDENET = "nudenet"
        private const val LOGITS = "logits"
        private const val CLASS_MAX = "classMax"
        private const val EMBEDDING = "embedding"
        private const val ROW_MEANS = "rowMeans"
        private const val STEP_MAX = "stepMax"

        /** The text models' synthetic pictures (convert.py's Golden). */
        private const val SIDE = 320
        private const val STEPS_DIMENSION = 1
    }
}
