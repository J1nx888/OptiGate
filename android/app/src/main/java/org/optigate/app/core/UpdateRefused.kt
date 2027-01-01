package org.optigate.app.core

/** An update that can't be installed, and why. */
class UpdateRefused(val reason: Reason) : Exception(reason.text) {

    /** `word` is what the box is told (dashboard/services/app_updates.py), `text` what the app's screen says. */
    enum class Reason(val word: String, val text: String) {
        TOO_LARGE("too_large", "the update is larger than this app accepts"),
        NO_ROOM("no_room", "the phone hasn't enough free storage"),
        CHANGED("changed", "the download isn't the app the box offered"),
        UNREADABLE("unreadable", "the update can't be read"),
        OTHER_APP("other_app", "the update is another app"),
        OTHER_VERSION("other_version", "the update isn't the offered version"),
        OTHER_KEY("other_key", "the update is signed with another key"),
        NOT_DOWNLOADED("not_downloaded", "the download failed"),
        NOT_INSTALLED("not_installed", "Android refused to install it"),
        ;

        companion object {
            fun of(word: String?): Reason? = entries.find { it.word == word }
        }
    }
}
