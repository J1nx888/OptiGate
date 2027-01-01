package org.optigate.app.device

import android.graphics.Bitmap

/**
 * NudeNet 320n (YOLOv8n, AGPL-3.0): 2,100 candidate boxes, each with four
 * box values and a score per body-part label. The spike only needs each
 * label's best score; the scanner's sexual path would use the exposed ones.
 */
class NudityDetector(private val model: OnnxModel) {

    fun prepare(bitmap: Bitmap): FloatArray = PixelTensor(bitmap).paddedSquare(SIZE)

    /** Each label's highest score over all candidates, in LABELS order. */
    fun labelMax(pixels: FloatArray): FloatArray {
        val output = model.run(INPUT, pixels, SHAPE)

        val candidates = output.size / ROWS

        return FloatArray(LABELS.size) { label ->
            val row = (BOX_VALUES + label) * candidates

            (0 until candidates).maxOf { output[row + it] }
        }
    }

    /** The highest score among the explicit labels. */
    fun explicit(pixels: FloatArray): Float {
        val scores = labelMax(pixels)

        return EXPLICIT.maxOf { scores[LABELS.indexOf(it)] }
    }

    companion object {
        const val FILE = "nudenet-320n.onnx"
        const val SIZE = 320

        /** NudeNet's own label order (nudenet.py, v3). */
        val LABELS = listOf(
            "FEMALE_GENITALIA_COVERED", "FACE_FEMALE", "BUTTOCKS_EXPOSED", "FEMALE_BREAST_EXPOSED",
            "FEMALE_GENITALIA_EXPOSED", "MALE_BREAST_EXPOSED", "ANUS_EXPOSED", "FEET_EXPOSED", "BELLY_COVERED",
            "FEET_COVERED", "ARMPITS_COVERED", "ARMPITS_EXPOSED", "FACE_MALE", "BELLY_EXPOSED",
            "MALE_GENITALIA_EXPOSED", "ANUS_COVERED", "FEMALE_BREAST_COVERED", "BUTTOCKS_COVERED",
        )

        private val EXPLICIT = listOf(
            "BUTTOCKS_EXPOSED", "FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED", "ANUS_EXPOSED", "MALE_GENITALIA_EXPOSED",
        )

        private const val INPUT = "images"
        private const val BOX_VALUES = 4
        private val ROWS = BOX_VALUES + LABELS.size
        private val SHAPE = longArrayOf(OnnxModel.BATCH, PixelTensor.CHANNELS.toLong(), SIZE.toLong(), SIZE.toLong())
    }
}
