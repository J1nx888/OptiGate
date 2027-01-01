package org.optigate.app.core

/** From which score on a piece keeps a picture from being sent, for either nudity model. */
enum class CloserLimit(private val marqo: Float, private val nudenet: Float) {
    STRICT(CautionLevel.STRICT.marqo, CautionLevel.STRICT.nudenet),

    /** A photo inside a picture is small and cut out roughly, and scores lower than it would alone. */
    FOUND_PHOTO(0.15f, 0.2f),
    ;

    fun reached(scores: NudityScores): Boolean = scores.nsfw >= marqo || scores.explicit >= nudenet
}

/** A part of a picture the closer look scores. One that doesn't decide can keep it from being sent, never make it sexual. */
class CloserPiece(val tile: Tile, val limit: CloserLimit, val decides: Boolean)

/** One of the closer look's scores: of the whole picture, or of a piece. */
class CloserScore(val scores: NudityScores, val limit: CloserLimit, val decides: Boolean)

/**
 * Which pieces of a picture the nudity models look at before it is sent
 * for its words (internal #534 slice 3d, design note 4.7), at its own detail: a
 * small photo in a screenshot is lost in the whole. Large squares of it,
 * then each photo found in it, cut out in several ways. Small squares
 * everywhere would take drawn text for skin (measured: design note 13, 3d).
 */
object CloserPieces {

    private val SQUARES = listOf(512, 768).map(::halfOverlapping)

    /** Inside a found photo: several side by side are found as one. */
    private val INSIDE = halfOverlapping(384)

    /** A found photo's box reaches past its edges by up to a window. */
    private val INSETS = listOf(0, 8, 16, 24)

    private const val LEAST_SIDE = 24

    /** Emoji and icons are found as boxes up to this size, which aren't looked at: nor is a photo this small. */
    private const val EMOJI_SIDE = 96

    /** Smaller ones take ordinary detail for skin too often to decide. */
    private const val DECIDING_SIDE = 256

    /** A photo darker or flatter than this can't be judged: the nudity models were made for ordinary light. */
    private const val LEAST_CONTRAST = 80

    /** A larger picture isn't looked at whole, and isn't sent. */
    const val MAX_PIXELS = 16_000_000L

    /** Nor is one with more pieces than this: about two minutes of the phone's time. */
    const val MOST = 700

    fun fit(width: Int, height: Int): Boolean = width.toLong() * height <= MAX_PIXELS

    /** Null when there are too many, or a photo in it can't be judged. */
    fun of(width: Int, height: Int, photos: List<FoundPhoto>): List<CloserPiece>? {
        require(width > 0 && height > 0 && fit(width, height)) { "a picture that can be looked at whole" }

        val squares = SQUARES.flatMap { it.over(width, height) }.map { CloserPiece(it, CloserLimit.STRICT, decides = true) }
        val larger = photos.filter { longest(it.box) > EMOJI_SIDE }
        val pieces = squares + larger.flatMap { cutOut(it.box) + inside(it.box) }

        return if (pieces.size > MOST || larger.any(::unsure)) null else pieces
    }

    /** Too dark or flat to judge, or several, each too small a part of it to be judged. */
    private fun unsure(photo: FoundPhoto): Boolean = photo.contrast < LEAST_CONTRAST || photo.several

    private fun cutOut(photo: Tile): List<CloserPiece> =
        INSETS.map { photo.inset(it) }.filter { it.width >= LEAST_SIDE && it.height >= LEAST_SIDE }.map {
            CloserPiece(it, CloserLimit.FOUND_PHOTO, decides = it == photo && longest(photo) >= DECIDING_SIDE)
        }

    private fun inside(photo: Tile): List<CloserPiece> =
        if (longest(photo) <= INSIDE.side) {
            emptyList()
        } else {
            INSIDE.over(photo.width, photo.height).map {
                CloserPiece(it.moved(photo.left, photo.top), CloserLimit.FOUND_PHOTO, decides = false)
            }
        }

    private fun longest(tile: Tile): Int = maxOf(tile.width, tile.height)

    /** Half of each square is in the next, so what one cuts another has whole. */
    private fun halfOverlapping(side: Int) = Tiling(side, side / 2)
}

/**
 * Whether a picture flagged only for its words may be sent (design note
 * 4.7; owner, 2026-11-30 and 2026-12-01): only when nothing in it reaches
 * its limit, the whole included, and its words, read again, still flag it.
 */
class CloserLook(private val rule: VerdictRule, private val level: CautionLevel) {

    /**
     * `first`: what the picture was flagged for. `scores`: taken one at a
     * time, the whole among them. Null when it isn't sure enough: the words
     * alone are told.
     */
    fun verdict(first: Verdict.OtherFlag, photo: ScannedPhoto, scores: Sequence<CloserScore>, words: () -> PictureWords?): Verdict? {
        require(first.record.flaggedBy == FlaggedBy.WORDS) { "a picture flagged only for its words" }

        var sure = true

        scores.forEach {
            if (it.decides && level.nudity(it.scores) == Nudity.AGREED) {
                return rule.withWords(rule.sexualPath(photo), photo, first.record.words)
            }

            sure = sure && !it.limit.reached(it.scores)
        }

        val again = if (sure) words() else null

        return if (again == null || again.categories.isEmpty()) null else rule.withWords(Verdict.Clean, photo, again)
    }
}
