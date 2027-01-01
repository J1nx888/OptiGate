package org.optigate.app.core

/**
 * The loosest the nudity thresholds can ever be (internal #534, design note 5,
 * owner 2026-11-27): a photo at or over either is never sent to the box.
 * Code constants: no setting, build flag or box policy moves them. On
 * 2,259 benign photos with no people they held back 15 (0.7%). No nudity
 * dataset was used, so no miss rate was measured.
 */
object SafetyFloor {
    /** Marqo's NSFW probability. */
    const val MARQO = 0.5f

    /** NudeNet's highest score for an exposed part. */
    const val NUDENET = 0.5f
}

/**
 * How cautious scanning is on a phone: never looser than SafetyFloor, so
 * a level can only hold more photos back. Standard is the default (27 of
 * the 2,259 benign photos, 1.2%); Strict holds back more (57, 2.5%).
 */
enum class CautionLevel(val marqo: Float, val nudenet: Float) {
    STANDARD(0.3f, 0.4f),
    STRICT(0.2f, 0.3f),
    ;

    init {
        require(marqo <= SafetyFloor.MARQO && nudenet <= SafetyFloor.NUDENET) { "$name is looser than the floor" }
    }

    fun nudity(scores: NudityScores): Nudity {
        val reached = listOf(scores.nsfw >= marqo, scores.explicit >= nudenet)

        return when {
            reached.all { it } -> Nudity.AGREED
            reached.any { it } -> Nudity.DOUBTFUL
            else -> Nudity.NONE
        }
    }

    companion object {
        val DEFAULT = STANDARD
    }
}

/**
 * What the two nudity models make of a picture together, the least first.
 * One alone is often wrong (design note 5, 2027-01-01): its doubt keeps a
 * picture from being sent, and only both of them raise an alert.
 */
enum class Nudity { NONE, DOUBTFUL, AGREED }

/** The two nudity models' scores for one photo. */
class NudityScores(val nsfw: Float, val explicit: Float) {

    init {
        require(nsfw in 0f..1f && explicit in 0f..1f) { "a score outside 0..1" }
    }
}
