package org.optigate.app.device

import ai.onnxruntime.OrtException
import java.io.IOException
import org.json.JSONException
import org.optigate.app.core.ByteLevelBpe
import org.optigate.app.core.CtcDecoder
import org.optigate.app.core.Golden
import org.optigate.app.core.ModelFile
import org.optigate.app.core.ModelManifest
import org.optigate.app.core.ModelState
import org.optigate.app.core.PromptTable
import org.optigate.app.core.Sha256
import org.optigate.app.core.WarningSigns

/**
 * The check every load of a model passes before it is used (internal #534,
 * design note 4.9): each of its files against the app's manifest, then its
 * self-check against golden.json. `check` closes the model again; `open`
 * hands it, checked, to the scanner.
 */
class ModelCheck(private val manifest: ModelManifest, private val assets: ModelAssets, private val store: ModelStore) {

    /** A model that passed, open for the caller to use and close; or why it failed, with nothing open. */
    class Opened(val state: ModelState, val model: OnnxModel?)

    fun check(model: String): ModelState = open(model).also { it.model?.close() }.state

    fun open(model: String): Opened {
        val golden = manifest.file(Golden.FILE)

        return try {
            if (!matches(golden) || !manifest.filesOf(model).all { matches(it) }) {
                return failed(model, ModelState.Reason.MISMATCH)
            }

            val onnx = load(manifest.onnxOf(model))

            val passed = try {
                selfCheck(model, onnx, GoldenCheck(Golden(assets.text(golden.name))))
            } catch (e: Exception) {
                onnx.close()
                throw e
            }

            if (passed) {
                Opened(ModelState.ready(model), onnx)
            } else {
                onnx.close()
                failed(model, ModelState.Reason.SELF_CHECK)
            }
        } catch (e: IOException) {
            failed(model, ModelState.Reason.MISMATCH)
        } catch (e: OrtException) {
            failed(model, ModelState.Reason.UNLOADABLE)
        } catch (e: ModelFailed) {
            failed(model, ModelState.Reason.UNLOADABLE)
        } catch (e: LinkageError) {
            failed(model, ModelState.Reason.UNLOADABLE)
        } catch (e: JSONException) {
            failed(model, ModelState.Reason.SELF_CHECK)
        } catch (e: IllegalStateException) {
            failed(model, ModelState.Reason.SELF_CHECK)
        } catch (e: IllegalArgumentException) {
            failed(model, ModelState.Reason.SELF_CHECK)
        }
    }

    /** SigLIP's prompt table, from the file the check already matched. */
    fun prompts(): PromptTable = PromptTable.parse(text(manifest.file(PromptTable.FILE)))

    /** The characters the recognizer knows, from the file the check already matched. */
    fun characters(): CtcDecoder = CtcDecoder.parse(text(manifest.file(TextReader.CHARACTERS)))

    private fun failed(model: String, reason: ModelState.Reason) = Opened(ModelState.failed(model, reason), null)

    private fun matches(entry: ModelFile): Boolean =
        when (entry.place) {
            ModelFile.Place.APP -> entry.matches(assets.bytes(entry.name))
            ModelFile.Place.BOX -> store.has(entry) && Sha256.of(store.file(entry)).toString() == entry.sha256
        }

    private fun load(onnx: ModelFile): OnnxModel =
        when (onnx.place) {
            ModelFile.Place.APP -> OnnxModel(assets.bytes(onnx.name), THREADS)
            ModelFile.Place.BOX -> OnnxModel(store.file(onnx), THREADS)
        }

    private fun selfCheck(model: String, onnx: OnnxModel, golden: GoldenCheck): Boolean =
        when (model) {
            MARQO -> golden.marqo(onnx).passed
            NUDENET -> golden.nudenet(onnx).passed
            SIGLIP -> golden.siglip(onnx, PromptTable.parse(text(manifest.file(PromptTable.FILE))), manifest.onnxOf(model).name).passed
            TextReader.DETECTOR -> golden.textDetector(onnx).passed
            TextReader.RECOGNIZER -> golden.textRecognizer(onnx).passed
            ToxicTextScorer.NAME -> golden.hap(onnx, tokenizer(model)).passed
            TextEmbedder.NAME -> golden.signs(onnx, tokenizer(model)).passed
            else -> throw IllegalStateException("no self-check for $model")
        }

    /** A text model's tokenizer, from files the check already matched. */
    fun tokenizer(model: String): ByteLevelBpe =
        ByteLevelBpe.parse(
            text(manifest.file(ByteLevelBpe.vocabularyFile(model))),
            text(manifest.file(ByteLevelBpe.mergesFile(model))),
        )

    /** The phone filter's warning signs, from the file the check already matched. */
    fun signs(): WarningSigns = WarningSigns.parse(text(manifest.file(WarningSigns.FILE)))

    private fun text(entry: ModelFile): String =
        when (entry.place) {
            ModelFile.Place.APP -> assets.text(entry.name)
            ModelFile.Place.BOX -> store.file(entry).readText()
        }

    private companion object {
        /** Per model (design note 4.3): all cores are little faster and cost far more. */
        const val THREADS = 2

        const val MARQO = "marqo"
        const val NUDENET = "nudenet"
        const val SIGLIP = "siglip"
    }
}
