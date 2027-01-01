package org.optigate.app.core

/**
 * The last release this phone downloaded in full and tried, by its file's
 * SHA-256, and when that try began. Kept through restarts: Android may end
 * the app while it installs, and the app started again must not fetch and
 * install the same file over and over.
 */
class TriedUpdate(val sha256: String, val atMs: Long) {

    /** `release` is this very file, and its day isn't over. */
    fun holdsBack(release: AppRelease, nowMs: Long): Boolean =
        release.sha256 == sha256 && !DailyWait(atMs).over(nowMs)
}
