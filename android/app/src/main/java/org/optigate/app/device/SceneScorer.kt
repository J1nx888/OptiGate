package org.optigate.app.device

import android.graphics.Bitmap
import org.optigate.app.core.PromptTable

/** SigLIP's image tower (8-bit or full): an image's unit-length embedding, scored against the prompt table. */
class SceneScorer(private val model: OnnxModel, private val prompts: PromptTable) {

    fun prepare(bitmap: Bitmap): FloatArray = PixelTensor(bitmap).stretched(SIZE, PixelTensor.Normalisation.CENTRED)

    fun embedding(pixels: FloatArray): FloatArray = model.run(INPUT, pixels, SHAPE)

    fun shares(pixels: FloatArray): Map<String, Float> = prompts.shares(embedding(pixels))

    companion object {
        const val QUANTIZED = "siglip-image-int8.onnx"
        const val FULL = "siglip-image-fp32.onnx"
        const val SIZE = 224

        private const val INPUT = "pixels"
        private val SHAPE = longArrayOf(OnnxModel.BATCH, PixelTensor.CHANNELS.toLong(), SIZE.toLong(), SIZE.toLong())
    }
}
