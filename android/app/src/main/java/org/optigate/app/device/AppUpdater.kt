package org.optigate.app.device

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import org.json.JSONException
import org.json.JSONObject
import org.optigate.app.core.AppRelease
import org.optigate.app.core.BoxError
import org.optigate.app.core.DownloadChunks
import org.optigate.app.core.TriedUpdate
import org.optigate.app.core.UpdateDue
import org.optigate.app.core.UpdateRefused
import org.optigate.app.core.UpdateRefused.Reason
import org.optigate.app.core.UpdateReport
import org.optigate.app.core.UpdateRoom

/**
 * When UpdateDue says so, asks the box which app release it offers and
 * installs it when it is newer (the internal design notes,
 * "Updates"). It must fit the phone's free storage, the download match
 * the offer's SHA-256 and pass UpdateCheck before it is installed. One
 * that can't be is kept in the log, and the box is told (internal #599). One
 * downloaded in full is tried once a day at most, however often the app
 * starts again (TriedUpdate), except on a full check-in.
 *
 * The download comes in ranges, each its own task on the phone's work
 * thread (`later`), so an alarm or a check-in never waits behind the whole
 * file (internal #463). A range that fails ends the try; UpdateDue decides when
 * the next one is.
 *
 * `offer` asks the box for its release, `part` for one range of its file;
 * `check` throws UpdateRefused, and `install` IOException.
 *
 * Not thread-safe: the phone's work thread only.
 */
class AppUpdater(
    private val log: ReportLog,
    private val offer: (Enrolment) -> JSONObject?,
    private val part: (Enrolment, LongRange) -> ByteArray,
    private val check: (File, AppRelease) -> Unit,
    private val install: (File) -> Unit,
    private val download: File,
    private val installedVersion: Long,
    private val later: (() -> Unit) -> Unit,
) {

    private val due = UpdateDue(installedVersion)

    /** The release being downloaded, while a download runs. */
    private var downloading: AppRelease? = null

    /** `offeredVersion` is the box policy's, null from an older box; `full` checks regardless. */
    fun updateIfDue(enrolment: Enrolment, nowMs: Long, offeredVersion: Long?, full: Boolean) {
        if (downloading != null || !due.claim(nowMs, offeredVersion, full)) {
            return
        }

        try {
            val release = offered(enrolment) ?: return
            val tried = log.triedUpdate()

            if (!full && tried != null && tried.holdsBack(release, nowMs)) {
                due.waitFrom(tried.atMs)
            } else {
                take(release, enrolment, nowMs)
            }
        } catch (e: BoxError) {
            log.updateFailed(e.code, installedVersion)
        } catch (e: JSONException) {
            log.updateFailed(UNREADABLE, installedVersion)
        } catch (e: IllegalArgumentException) {
            log.updateFailed(UNREADABLE, installedVersion)
        } catch (e: IOException) {
            log.updateFailed(e.message ?: OFFLINE, installedVersion)
        }
    }

    /** What the box is told of updates with each check-in. */
    fun report(): UpdateReport = UpdateReport(log.refusedUpdate(installedVersion), room())

    private fun room() = UpdateRoom(checkNotNull(download.parentFile).usableSpace)

    /** The box's release when it is newer than this app. */
    private fun offered(enrolment: Enrolment): AppRelease? {
        val answer = offer(enrolment) ?: throw IOException(EMPTY)
        val release = AppRelease.from(answer)?.takeIf { it.isNewerThan(installedVersion) }

        if (release == null) {
            log.updateChecked()
        }

        return release
    }

    /** Noted before anything is tried: Android's answer to the install can come at any time after. */
    private fun take(release: AppRelease, enrolment: Enrolment, nowMs: Long) {
        log.updateOffered(release)
        download.delete()

        try {
            room().check(release.size)
        } catch (e: UpdateRefused) {
            log.updateRefused(e.reason, e.reason.text)
            return
        }

        downloading = release
        later { step(release, enrolment, nowMs) }
    }

    /** One range, then the next as a task of its own; once it is all here, the checks and the install. */
    private fun step(release: AppRelease, enrolment: Enrolment, nowMs: Long) {
        try {
            val range = DownloadChunks(release.size, CHUNK_BYTES).next(download.length())

            if (range == null) {
                finish(release, nowMs)
                return
            }

            fetch(range, enrolment)
            later { step(release, enrolment, nowMs) }
        } catch (e: UpdateRefused) {
            log.updateRefused(e.reason, e.reason.text)
            stop()
        } catch (e: RuntimeException) {
            log.updateRefused(Reason.NOT_DOWNLOADED, Reason.NOT_DOWNLOADED.text)
            stop()
        }
    }

    private fun fetch(range: LongRange, enrolment: Enrolment) {
        try {
            val bytes = part(enrolment, range)
            FileOutputStream(download, true).use { it.write(bytes) }
        } catch (e: IOException) {
            throw UpdateRefused(Reason.NOT_DOWNLOADED)
        } catch (e: BoxError) {
            throw UpdateRefused(Reason.NOT_DOWNLOADED)
        }
    }

    /** Noted as tried first: Android may end the app during the install, before anything here runs again. */
    private fun finish(release: AppRelease, nowMs: Long) {
        log.updateTried(TriedUpdate(release.sha256, nowMs))

        try {
            if (!release.matches(download)) {
                throw UpdateRefused(Reason.CHANGED)
            }

            check(download, release)
            handOver()
        } finally {
            stop()
        }
    }

    private fun handOver() {
        try {
            install(download)
        } catch (e: IOException) {
            throw UpdateRefused(Reason.NOT_INSTALLED)
        }
    }

    private fun stop() {
        downloading = null
        download.delete()
    }

    private companion object {
        const val EMPTY = "The box sent an empty answer."
        const val UNREADABLE = "the box's answer couldn't be read"
        const val OFFLINE = "the box couldn't be reached"

        // As safety models' ranges: about 30 requests for a 115 MB app.
        const val CHUNK_BYTES = 4L * 1024L * 1024L
    }
}
