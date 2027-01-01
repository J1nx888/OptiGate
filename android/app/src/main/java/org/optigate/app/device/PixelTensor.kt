package org.optigate.app.device

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Rect

/**
 * Turns a picture into a model's input: planar channels (all red, then
 * green, then blue, or BGR for PP-OCR), each value normalised as the
 * model was trained.
 */
class PixelTensor(private val bitmap: Bitmap) {

    /** Stretched to size x size, RGB, (v / 255 - mean) / std. Marqo and SigLIP. */
    fun stretched(size: Int, normalisation: Normalisation): FloatArray =
        planar(Bitmap.createScaledBitmap(bitmap, size, size, true), normalisation, Order.RGB)

    /** Padded bottom and right with black to a square, then scaled to size, RGB, v / 255. NudeNet. */
    fun paddedSquare(size: Int): FloatArray {
        val side = maxOf(bitmap.width, bitmap.height)

        val square = Bitmap.createBitmap(side, side, Bitmap.Config.ARGB_8888)

        Canvas(square).apply {
            drawColor(Color.BLACK)
            drawBitmap(bitmap, 0f, 0f, null)
        }

        return planar(Bitmap.createScaledBitmap(square, size, size, true), Normalisation.UNIT, Order.RGB)
    }

    /** For PP-OCR's detector: scaled so the longer side is at most maxSide, both sides a multiple of 32, BGR. */
    fun forTextDetection(maxSide: Int): Scaled {
        val ratio = minOf(1f, maxSide.toFloat() / maxOf(bitmap.width, bitmap.height))

        val width = multiple(bitmap.width * ratio)

        val height = multiple(bitmap.height * ratio)

        val scaled = Bitmap.createScaledBitmap(bitmap, width, height, true)

        return Scaled(planar(scaled, Normalisation.IMAGENET, Order.BGR), width, height)
    }

    /** For PP-OCR's recognizer: one text box cropped, scaled to the model's height, BGR, centred to -1..1. */
    fun forTextLine(box: Rect, height: Int, maxWidth: Int): Scaled {
        val crop = Bitmap.createBitmap(bitmap, box.left, box.top, box.width(), box.height())

        val width = (height.toFloat() * crop.width / crop.height).toInt().coerceIn(MIN_LINE_WIDTH, maxWidth)

        return Scaled(planar(Bitmap.createScaledBitmap(crop, width, height, true), Normalisation.CENTRED, Order.BGR), width, height)
    }

    private fun planar(scaled: Bitmap, normalisation: Normalisation, order: Order): FloatArray {
        val pixels = ArgbPixels(scaled).read()

        val plane = pixels.size

        val values = FloatArray(CHANNELS * plane)

        for (index in pixels.indices) {
            val pixel = pixels[index]

            val first = if (order == Order.RGB) Color.red(pixel) else Color.blue(pixel)

            val last = if (order == Order.RGB) Color.blue(pixel) else Color.red(pixel)

            values[index] = normalisation.apply(first, FIRST)
            values[plane + index] = normalisation.apply(Color.green(pixel), SECOND)
            values[2 * plane + index] = normalisation.apply(last, THIRD)
        }

        return values
    }

    private fun multiple(side: Float): Int = maxOf(STRIDE, (side / STRIDE).toInt() * STRIDE)

    /** A prepared input and the size it was scaled to. */
    class Scaled(val values: FloatArray, val width: Int, val height: Int)

    private enum class Order { RGB, BGR }

    /** (value / 255 - mean) / std, per channel in the input's own channel order. */
    class Normalisation(private val mean: FloatArray, private val std: FloatArray) {

        init {
            require(mean.size == CHANNELS && std.size == CHANNELS) { "three channels" }
        }

        fun apply(value: Int, channel: Int): Float = (value / MAX_LEVEL - mean[channel]) / std[channel]

        companion object {
            private const val MAX_LEVEL = 255f

            val UNIT = Normalisation(floatArrayOf(0f, 0f, 0f), floatArrayOf(1f, 1f, 1f))

            val CENTRED = Normalisation(floatArrayOf(0.5f, 0.5f, 0.5f), floatArrayOf(0.5f, 0.5f, 0.5f))

            /** PP-OCR's detector settings (inference.yml), applied to BGR channels as PaddleOCR does. */
            val IMAGENET = Normalisation(floatArrayOf(0.485f, 0.456f, 0.406f), floatArrayOf(0.229f, 0.224f, 0.225f))
        }
    }

    companion object {
        const val CHANNELS = 3

        private const val STRIDE = 32
        private const val MIN_LINE_WIDTH = 8
        private const val FIRST = 0
        private const val SECOND = 1
        private const val THIRD = 2
    }
}
