package org.optigate.app.device

import android.graphics.Bitmap
import org.optigate.app.core.Scores

/** Marqo's ViT-tiny (384 px): the chance an image is NSFW (labels from marqo-labels.json: NSFW, SFW). */
class NsfwClassifier(private val model: OnnxModel) {

    fun logits(pixels: FloatArray): FloatArray = model.run(INPUT, pixels, SHAPE)

    fun prepare(bitmap: Bitmap): FloatArray = PixelTensor(bitmap).stretched(SIZE, PixelTensor.Normalisation.CENTRED)

    fun nsfw(pixels: FloatArray): Float = Scores.softmax(logits(pixels))[NSFW]

    companion object {
        const val FILE = "marqo-nsfw-384.onnx"
        const val SIZE = 384

        private const val INPUT = "pixels"
        private const val NSFW = 0
        private val SHAPE = longArrayOf(OnnxModel.BATCH, PixelTensor.CHANNELS.toLong(), SIZE.toLong(), SIZE.toLong())
    }
}
