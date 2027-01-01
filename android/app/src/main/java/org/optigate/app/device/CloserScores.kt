package org.optigate.app.device

import android.graphics.Bitmap
import org.optigate.app.core.CloserLimit
import org.optigate.app.core.CloserPiece
import org.optigate.app.core.CloserScore
import org.optigate.app.core.Detail
import org.optigate.app.core.NudityScores

/**
 * The nudity models' scores of a picture: the whole, as small as they
 * always see it, then each piece at its own detail that shows anything,
 * one at a time.
 */
class CloserScores(
    private val whole: Bitmap,
    private val picture: Bitmap,
    private val pieces: List<CloserPiece>,
    private val score: (Bitmap) -> NudityScores,
) {

    fun each(): Sequence<CloserScore> = sequenceOf(CloserScore(score(whole), CloserLimit.STRICT, WHOLE_DECIDES)) + pieces.asSequence().mapNotNull { piece(it) }

    private fun piece(piece: CloserPiece): CloserScore? {
        val tile = piece.tile
        val part = Bitmap.createBitmap(picture, tile.left, tile.top, tile.width, tile.height)

        return try {
            if (Detail(ArgbPixels(part).read()).none()) null else CloserScore(score(part), piece.limit, piece.decides)
        } finally {
            // A part as large as the picture is the picture itself, which stays.
            if (part !== picture) {
                part.recycle()
            }
        }
    }

    private companion object {
        const val WHOLE_DECIDES = true
    }
}
