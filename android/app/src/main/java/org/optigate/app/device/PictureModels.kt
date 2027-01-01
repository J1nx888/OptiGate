package org.optigate.app.device

import android.graphics.Bitmap
import org.optigate.app.core.NudityScores
import org.optigate.app.core.PictureWords
import org.optigate.app.core.ScannedPhoto
import org.optigate.app.core.Verdict

/** The picture models, opened for one run (SafetyScanner), as a video's frames are judged through them (internal #534 step 4b). */
interface PictureModels {

    fun nudity(view: Bitmap): NudityScores

    /** SigLIP's share per category, neutral included. */
    fun scenes(view: Bitmap): Map<String, Float>

    /** Of a picture decoded to TextTiles.scale, which this releases; null when words aren't read. */
    fun words(picture: Bitmap): PictureWords?

    /** 3d's closer look at a picture flagged only for its words: `whole` as the models see it, `picture` at its own detail. Null when unsure. */
    fun closely(first: Verdict.OtherFlag, photo: ScannedPhoto, whole: Bitmap, picture: Bitmap): Verdict?
}
