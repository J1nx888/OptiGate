package org.optigate.app.device

import android.content.res.AssetManager
import java.io.IOException
import org.optigate.app.core.WordList

/** The word list inside the APK (internal #534 slice 3c; safety-models/words.py writes it), read once. */
class WordListAsset(private val assets: AssetManager, private val log: (String, Throwable?) -> Unit) {

    /** Null when it can't be read: no words are read then, and parents are told. */
    val list: WordList? by lazy {
        try {
            WordList.parse(assets.open(FILE).use { it.readBytes() }.toString(Charsets.UTF_8))
        } catch (e: IOException) {
            log(UNREADABLE, e)
            null
        } catch (e: IllegalArgumentException) {
            log(UNREADABLE, e)
            null
        }
    }

    private companion object {
        const val FILE = "safety/words.txt"
        const val UNREADABLE = "safety scanning: the app's word list can't be read"
    }
}
