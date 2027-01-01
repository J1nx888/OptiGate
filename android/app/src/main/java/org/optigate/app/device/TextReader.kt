package org.optigate.app.device

import android.graphics.Bitmap
import android.graphics.Rect
import org.optigate.app.core.CtcDecoder
import org.optigate.app.core.ReadLine
import org.optigate.app.core.TextBoxFinder
import org.optigate.app.core.TextBoxes
import org.optigate.app.core.TextTiles

/**
 * PP-OCRv6 (internal #534): finds the text lines in a picture and reads each
 * one. Small words are found in tiles at the picture's own detail
 * (TextTiles), words too large for a tile in the whole picture, smaller.
 */
class TextReader(
    private val detector: OnnxModel,
    private val recognizer: OnnxModel,
    private val decoder: CtcDecoder,
    private val finder: TextBoxFinder = TextBoxFinder(maxBoxes = TILE_BOXES),
) {

    fun read(bitmap: Bitmap): List<ReadLine> {
        val found = inTiles(bitmap) + large(bitmap)

        val pixels = PixelTensor(bitmap)

        return TextBoxes.merged(found).take(MAX_LINES).map { line(it, pixels) }.filter { it.text.isNotBlank() && it.confidence >= SURE }
    }

    private fun inTiles(bitmap: Bitmap): List<TextBoxes.Found> {
        val tiles = TextTiles(bitmap.width, bitmap.height)

        return tiles.tiles().flatMap { tile ->
            val part = Bitmap.createBitmap(bitmap, tile.left, tile.top, tile.width, tile.height)

            detect(part, TextTiles.SIDE)
                .also { if (part !== bitmap) part.recycle() }
                .map { TextBoxes.Found(moved(it, tile.left, tile.top), tiles.cut(it, tile)) }
        }
    }

    private fun large(bitmap: Bitmap): List<TextBoxes.Found> {
        val longest = maxOf(bitmap.width, bitmap.height)

        if (longest <= MAX_SIDE) {
            return emptyList()
        }

        val ratio = MAX_SIDE.toFloat() / longest

        return detect(bitmap, MAX_SIDE).filter { (it.bottom - it.top) * ratio >= LARGE }.map { TextBoxes.Found(it, cut = false) }
    }

    /** In the bitmap's own coordinates. */
    private fun detect(bitmap: Bitmap, side: Int): List<TextBoxFinder.Box> {
        val input = PixelTensor(bitmap).forTextDetection(side)

        val map = detector.run(INPUT, input.values, shape(input.width, input.height))

        return finder.find(map, input.width, input.height).map { scaled(it, bitmap, input) }
    }

    private fun line(box: TextBoxFinder.Box, pixels: PixelTensor): ReadLine {
        val input = pixels.forTextLine(Rect(box.left, box.top, box.right, box.bottom), LINE_HEIGHT, MAX_LINE_WIDTH)

        val scores = recognizer.run(INPUT, input.values, shape(input.width, input.height))

        val read = decoder.read(scores, recognizer.lastShape[STEPS_DIMENSION].toInt())

        return ReadLine(read.text, box.left, box.top, box.right, box.bottom, read.confidence)
    }

    private fun scaled(box: TextBoxFinder.Box, bitmap: Bitmap, input: PixelTensor.Scaled): TextBoxFinder.Box {
        val x = bitmap.width.toFloat() / input.width
        val y = bitmap.height.toFloat() / input.height

        val left = (box.left * x).toInt()
        val top = (box.top * y).toInt()

        return box.copy(
            left = left,
            top = top,
            right = (box.right * x).toInt().coerceIn(left + 1, bitmap.width),
            bottom = (box.bottom * y).toInt().coerceIn(top + 1, bitmap.height),
        )
    }

    private fun moved(box: TextBoxFinder.Box, x: Int, y: Int): TextBoxFinder.Box =
        box.copy(left = box.left + x, top = box.top + y, right = box.right + x, bottom = box.bottom + y)

    private fun shape(width: Int, height: Int): LongArray =
        longArrayOf(OnnxModel.BATCH, PixelTensor.CHANNELS.toLong(), height.toLong(), width.toLong())

    companion object {
        const val DETECTOR = "ocr-tiny-det"
        const val RECOGNIZER = "ocr-tiny-rec"
        const val CHARACTERS = "ocr-tiny-rec-dict.txt"
        const val INPUT = "x"
        const val LINE_HEIGHT = 48

        private const val MAX_SIDE = 960
        private const val MAX_LINE_WIDTH = 2_000
        private const val TILE_BOXES = 500
        private const val MAX_LINES = 1_000
        private const val STEPS_DIMENSION = 1

        /** In the whole picture scaled to MAX_SIDE, words at least this tall are found better there than in tiles. */
        private const val LARGE = 32

        /** PP-OCR's own limit: a line read less surely is noise. */
        private const val SURE = 0.5f
    }
}
