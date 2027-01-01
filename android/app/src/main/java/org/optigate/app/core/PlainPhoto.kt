package org.optigate.app.core

/** The file holds something a plain photo doesn't (internal #534, design note 4.7): its alert stays text only. */
class NotPlain(reason: String) : Exception(reason)

/** One photo and nothing else, its metadata removed, and how it must be turned to be seen upright. */
class PlainPhoto(val bytes: ByteArray, val orientation: PhotoOrientation) {

    init {
        require(bytes.size in 1..MAX_BYTES) { "a plain photo of 1 to $MAX_BYTES bytes" }
    }

    companion object {
        /** The box takes no larger photo. */
        const val MAX_BYTES = 32 * 1024 * 1024
    }
}

/** EXIF's eight orientations: turned clockwise by `degrees`, then mirrored left to right. */
enum class PhotoOrientation(val exif: Int, val degrees: Int, val mirrored: Boolean) {
    UPRIGHT(1, 0, false),
    MIRRORED(2, 0, true),
    UPSIDE_DOWN(3, 180, false),
    UPSIDE_DOWN_MIRRORED(4, 180, true),
    QUARTER_MIRRORED(5, 90, true),
    QUARTER(6, 90, false),
    THREE_QUARTERS_MIRRORED(7, 270, true),
    THREE_QUARTERS(8, 270, false),
    ;

    companion object {
        /** An orientation EXIF doesn't define is shown as it is stored. */
        fun of(exif: Int): PhotoOrientation = entries.firstOrNull { it.exif == exif } ?: UPRIGHT
    }
}
