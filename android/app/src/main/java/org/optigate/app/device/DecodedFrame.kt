package org.optigate.app.device

import android.graphics.Bitmap
import android.media.Image
import kotlin.math.roundToInt
import org.optigate.app.core.DifferenceHash
import org.optigate.app.core.FrameTurn
import org.optigate.app.core.YuvMatrix

/**
 * One decoded video frame, in the decoder's own memory (internal #534 step 4b):
 * its difference hash from a grid of its brightness, and pictures of it
 * turned upright, scaled down, made only when asked. Valid only until the
 * decoder takes its buffer back.
 */
class DecodedFrame(private val image: Image, val timeUs: Long, degrees: Int, private val matrix: YuvMatrix) {

    private val crop = image.cropRect

    private val turn = FrameTurn(degrees, crop.width(), crop.height())

    private val luma = image.planes[LUMA]

    private val blueness = image.planes[BLUE]

    private val redness = image.planes[RED]

    val width: Int = turn.uprightWidth

    val height: Int = turn.uprightHeight

    fun hash(): Long {
        val grid = IntArray(DifferenceHash.GRID_WIDTH * DifferenceHash.GRID_HEIGHT)

        for (row in 0 until DifferenceHash.GRID_HEIGHT) {
            for (column in 0 until DifferenceHash.GRID_WIDTH) {
                grid[row * DifferenceHash.GRID_WIDTH + column] = cellBrightness(column, row)
            }
        }

        return DifferenceHash(grid).value()
    }

    /** Upright, at most `longest` pixels on its long side; never larger than the frame. */
    fun bitmap(longest: Int): Bitmap {
        val scale = minOf(1f, longest.toFloat() / maxOf(width, height))
        val outWidth = maxOf(1, (width * scale).roundToInt())
        val outHeight = maxOf(1, (height * scale).roundToInt())
        val pixels = IntArray(outWidth * outHeight)

        for (y in 0 until outHeight) {
            val uprightY = minOf(height - 1, (y / scale).toInt())

            for (x in 0 until outWidth) {
                val uprightX = minOf(width - 1, (x / scale).toInt())

                pixels[y * outWidth + x] = pixel(turn.sourceX(uprightX, uprightY), turn.sourceY(uprightX, uprightY))
            }
        }

        return Bitmap.createBitmap(pixels, outWidth, outHeight, Bitmap.Config.ARGB_8888)
    }

    /** `x`, `y` within the crop, as decoded. */
    private fun pixel(x: Int, y: Int): Int {
        val column = crop.left + x
        val row = crop.top + y

        return matrix.argb(sample(luma, column, row), sample(blueness, column / CHROMA_STEP, row / CHROMA_STEP), sample(redness, column / CHROMA_STEP, row / CHROMA_STEP))
    }

    private fun cellBrightness(column: Int, row: Int): Int {
        val cellWidth = crop.width().toFloat() / DifferenceHash.GRID_WIDTH
        val cellHeight = crop.height().toFloat() / DifferenceHash.GRID_HEIGHT
        var sum = 0

        for (j in 0 until POINTS) {
            for (i in 0 until POINTS) {
                val x = crop.left + ((column + (i + HALF) / POINTS) * cellWidth).toInt()
                val y = crop.top + ((row + (j + HALF) / POINTS) * cellHeight).toInt()

                sum += sample(luma, x, y)
            }
        }

        return sum / (POINTS * POINTS)
    }

    private fun sample(plane: Image.Plane, x: Int, y: Int): Int = plane.buffer.get(y * plane.rowStride + x * plane.pixelStride).toInt() and BYTE

    private companion object {
        const val LUMA = 0
        const val BLUE = 1
        const val RED = 2

        /** Colour is kept at half the size each way (YUV 4:2:0). */
        const val CHROMA_STEP = 2

        /** Each cell's brightness is the mean of a few points across it. */
        const val POINTS = 4
        const val HALF = 0.5f
        const val BYTE = 255
    }
}
