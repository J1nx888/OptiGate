package org.optigate.app.spike.models

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import org.json.JSONObject
import org.optigate.app.core.ByteLevelBpe
import org.optigate.app.core.CtcDecoder
import org.optigate.app.core.Golden
import org.optigate.app.core.PromptTable
import org.optigate.app.device.GoldenCheck
import org.optigate.app.device.NsfwClassifier
import org.optigate.app.device.NudityDetector
import org.optigate.app.device.OnnxModel
import org.optigate.app.device.SceneScorer
import org.optigate.app.device.TextReader
import org.optigate.app.device.ToxicTextScorer
import org.optigate.app.spike.SpikeLog

/**
 * Before any timing: is every pushed file the one convert.py made, and
 * does each model give, on this phone's ONNX Runtime, what it gave on the
 * PC (golden.json)? Also the tokenizer against the PC's token ids, and
 * OCR on a line of text drawn here.
 */
class ModelSelfCheck(private val models: ModelFiles, private val log: SpikeLog) {

    fun run(): JSONObject {
        val report = JSONObject()

        report.put("checksums", attempt { checksums() })

        val golden = Golden(models.text(Golden.FILE))

        if (models.has(NsfwClassifier.FILE)) {
            report.put("marqo", attempt { marqo(golden) })
        }

        if (models.has(NudityDetector.FILE)) {
            report.put("nudenet", attempt { nudenet(golden) })
        }

        listOf(SceneScorer.QUANTIZED, SceneScorer.FULL)
            .filter { models.has(it) }
            .forEach { file -> report.put(file, attempt { siglip(golden, file) }) }

        if (models.has(ToxicTextScorer.FILE)) {
            report.put("hap", attempt { hap(golden) })
        }

        listOf(TINY, SMALL)
            .filter { models.has("ocr-$it-det.onnx") && models.has("ocr-$it-rec.onnx") }
            .forEach { report.put("ocr-$it", attempt { ocr(it) }) }

        log.append(SpikeLog.MODELS, JSONObject().put("selfCheck", report))

        return report
    }

    /** One check's result; a failure (a class that won't initialise included) fails that check, not the rest. */
    private fun attempt(test: () -> JSONObject): JSONObject =
        try {
            test()
        } catch (failure: RuntimeException) {
            failed(failure)
        } catch (failure: LinkageError) {
            failed(failure)
        }

    private fun failed(failure: Throwable): JSONObject = JSONObject().put(OK, false).put("error", "$failure / ${failure.cause}")

    private fun checksums(): JSONObject {
        val missing = models.names().filterNot { models.has(it) }

        models.names().filter { models.has(it) }.forEach { models.verified(it) }

        return JSONObject().put(OK, missing.isEmpty()).put("files", models.names().size).put("missing", missing.joinToString())
    }

    private fun marqo(golden: Golden): JSONObject =
        OnnxModel(models.verified(NsfwClassifier.FILE), ALL_CORES).use { model -> reported(GoldenCheck(golden).marqo(model)) }

    private fun nudenet(golden: Golden): JSONObject =
        OnnxModel(models.verified(NudityDetector.FILE), ALL_CORES).use { model -> reported(GoldenCheck(golden).nudenet(model)) }

    private fun siglip(golden: Golden, file: String): JSONObject =
        OnnxModel(models.verified(file), ALL_CORES).use { model ->
            reported(GoldenCheck(golden).siglip(model, PromptTable.parse(models.text(PromptTable.FILE)), file))
        }

    private fun hap(golden: Golden): JSONObject {
        val tokenizer = ByteLevelBpe.parse(models.text(ByteLevelBpe.vocabularyFile(ToxicTextScorer.NAME)), models.text(ByteLevelBpe.mergesFile(ToxicTextScorer.NAME)))

        val wrongTokens = golden.hapCases().filter { tokenizer.encode(it.text) != it.ids }.map { it.text }

        return OnnxModel(models.verified(ToxicTextScorer.FILE), ALL_CORES)
            .use { model -> reported(GoldenCheck(golden).hap(model, tokenizer)) }
            .put("tokenizerMismatches", wrongTokens.joinToString(" | "))
    }

    /** A line drawn here, read back: the text is our own, so it can be shown. */
    private fun ocr(size: String): JSONObject {
        val picture = Bitmap.createBitmap(OCR_WIDTH, OCR_HEIGHT, Bitmap.Config.ARGB_8888)

        Canvas(picture).apply {
            drawColor(Color.WHITE)
            drawText(OCR_TEXT, OCR_MARGIN, OCR_BASELINE, Paint().apply { color = Color.BLACK; textSize = OCR_TEXT_SIZE; isAntiAlias = true })
        }

        OnnxModel(models.verified("ocr-$size-det.onnx"), ALL_CORES).use { detector ->
            OnnxModel(models.verified("ocr-$size-rec.onnx"), ALL_CORES).use { recognizer ->
                val lines = TextReader(detector, recognizer, CtcDecoder.parse(models.text("ocr-$size-rec-dict.txt"))).read(picture)

                val text = lines.joinToString(" ") { it.text }

                return JSONObject()
                    .put(OK, text.replace(" ", "").contains(OCR_TEXT.replace(" ", ""), ignoreCase = true))
                    .put("drawn", OCR_TEXT)
                    .put("read", text)
            }
        }
    }

    private fun reported(result: GoldenCheck.Result): JSONObject =
        JSONObject()
            .put(OK, result.passed)
            .put("largestDifference", result.largestDifference)
            .put("tolerance", result.tolerance)

    private companion object {
        const val OK = "ok"
        const val ALL_CORES = 0
        const val TINY = "tiny"
        const val SMALL = "small"
        const val OCR_TEXT = "OptiGate test 2026"
        const val OCR_WIDTH = 900
        const val OCR_HEIGHT = 200
        const val OCR_MARGIN = 40f
        const val OCR_BASELINE = 130f
        const val OCR_TEXT_SIZE = 72f
    }
}
