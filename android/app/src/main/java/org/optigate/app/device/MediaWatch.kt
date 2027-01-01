package org.optigate.app.device

import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.ComponentName
import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.FileObserver
import android.os.Handler
import android.os.HandlerThread
import android.provider.MediaStore
import android.util.Log
import java.io.File
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.optigate.app.SafetySetupJob
import org.optigate.app.SafetySweepJob
import org.optigate.app.SafetyTriggerJob
import org.optigate.app.core.NewAlerts
import org.optigate.app.core.PhoneAlert
import org.optigate.app.core.SafetyBacklog
import org.optigate.app.core.SetupGate
import org.optigate.app.core.SetupProgress
import org.optigate.app.core.VideoGate

/**
 * Wakes the look for new photos and videos (internal #534,
 * the internal design notes 4.2): an observer on the media index
 * while the process lives, a job Android starts when the index changes,
 * watchers on the hidden folders, and a sweep every 15 minutes that
 * survives a restart. Each look runs on its own thread, one at a time, and
 * the photos waiting are checked after it (BacklogScan). While the setup
 * scan has photos left (slice 3e), a job starts a look once the phone is
 * plugged in, and each slice of it is followed by another look. While new
 * videos wait for the phone to be plugged in or on Wi-Fi (step 4b), a job
 * for each starts a look then.
 * Only once the phone was unlocked: the media and the ledger are locked
 * until then.
 */
class MediaWatch(
    private val context: Context,
    private val finder: MediaFinder,
    private val checks: BacklogScan,
    private val gate: SetupGate,
    private val videoGate: VideoGate,
    private val unlocked: () -> Boolean,
    private val alerted: () -> Unit,
) {

    private val scheduler = context.getSystemService(JobScheduler::class.java)

    private val work: ExecutorService = Executors.newSingleThreadExecutor()

    private val handler: Handler by lazy { Handler(HandlerThread(THREAD).apply { start() }.looper) }

    private var observer: ContentObserver? = null

    /** False once scanning is off: a look still queued then must not make a new ledger. */
    @Volatile
    private var watching = false

    private var folderWatch: FileObserver? = null

    private val newAlerts = NewAlerts()

    /** One walk for a burst of changes in the hidden folders. */
    private val walk = Runnable { look(full = true) }

    /** Watching, and one full look now. */
    fun start() {
        if (keep()) {
            look(full = true)
        }
    }

    /** Watching again if something stopped it; false while the phone is still locked. */
    fun keep(): Boolean {
        if (!unlocked()) {
            return false
        }

        watching = true
        observe()
        scheduleTrigger()
        scheduleSweep()

        return true
    }

    /**
     * Scanning is off: nothing watches, and the ledger is deleted now, once
     * the phone can reach it; before the access goes, since taking it
     * away ends the app's process.
     */
    @Synchronized
    fun stop() {
        watching = false
        observer?.let { context.contentResolver.unregisterContentObserver(it) }
        observer = null
        folderWatch?.stopWatching()
        folderWatch = null
        handler.removeCallbacks(walk)

        scheduler.cancel(TRIGGER_JOB)
        scheduler.cancel(SWEEP_JOB)
        scheduler.cancel(SETUP_JOB)
        VIDEO_JOBS.forEach { scheduler.cancel(it) }

        if (unlocked()) {
            finder.forget()
        }
    }

    fun look(full: Boolean, done: () -> Unit = {}) {
        work.execute {
            try {
                finder.look(full) { watching }

                val more = checks.run { watching }

                if (watching && newAlerts.anyIn(finder.alertIds())) {
                    alerted()
                }

                if (watching) {
                    keepSetup(more)
                    keepVideos()
                }

                if (full) {
                    watchFolders(finder.hiddenFolders)
                }

                if (watching && finder.unsettled()) {
                    lookAgainSoon(FOLLOW_UP_MS)
                }
            } catch (failure: RuntimeException) {
                Log.w(TAG, "safety scanning: looking for new media failed", failure)
            } finally {
                done()
            }
        }
    }

    /** A model photos may be waiting for passed its check. */
    fun modelReady() {
        if (watching) {
            look(full = false)
        }
    }

    /** Null while the phone is still locked. */
    fun backlog(): SafetyBacklog? = if (unlocked()) finder.backlog(gate::waiting) else null

    /** The alerts waiting for the box; none while the phone is still locked. */
    fun pendingAlerts(): List<PhoneAlert> = if (unlocked() && watching) finder.pendingAlerts() else emptyList()

    fun alertsSent(ids: Set<String>) {
        finder.alertsSent(ids) { watching }
    }

    /** Work on the queued photos; null while the phone is still locked, or scanning is off. */
    fun <T> withPhotos(work: (PhotoQueue) -> T): T? = if (unlocked()) finder.withPhotos({ watching }, work) else null

    /** A content-trigger job fires once, so it is set again after every run. */
    fun scheduleTrigger() {
        val builder = JobInfo.Builder(TRIGGER_JOB, ComponentName(context, SafetyTriggerJob::class.java))
            .setTriggerContentUpdateDelay(UPDATE_DELAY_MS)
            .setTriggerContentMaxDelay(MAX_DELAY_MS)

        WATCHED.forEach {
            builder.addTriggerContentUri(JobInfo.TriggerContentUri(it, JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
        }

        scheduler.schedule(builder.build())
    }

    /**
     * The next slice now, or, while it waits to be plugged in, the job that
     * starts one then. Waiting for room, the sweep takes it up again: a job
     * would start at once and find no more room.
     */
    private fun keepSetup(more: Boolean) {
        if (more) {
            look(full = false)
            return
        }

        val next = finder.nextSetup()

        if (next == null) {
            scheduler.cancel(SETUP_JOB)
            return
        }

        if (gate.waiting(next) == SetupProgress.Waiting.CHARGING && scheduler.getPendingJob(SETUP_JOB) == null) {
            val job = JobInfo.Builder(SETUP_JOB, ComponentName(context, SafetySetupJob::class.java))
                .setRequiresCharging(true)
                .build()

            scheduler.schedule(job)
        }
    }

    /** Videos waiting while the phone is neither plugged in nor on Wi-Fi: a job for each, which ever comes first. */
    private fun keepVideos() {
        if (finder.waitingVideos().isEmpty() || videoGate.open()) {
            VIDEO_JOBS.forEach { scheduler.cancel(it) }
            return
        }

        if (scheduler.getPendingJob(VIDEO_PLUGGED_JOB) == null) {
            scheduler.schedule(videoJob(VIDEO_PLUGGED_JOB).setRequiresCharging(true).build())
        }

        if (scheduler.getPendingJob(VIDEO_WIFI_JOB) == null) {
            scheduler.schedule(videoJob(VIDEO_WIFI_JOB).setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED).build())
        }
    }

    private fun videoJob(id: Int): JobInfo.Builder = JobInfo.Builder(id, ComponentName(context, SafetySetupJob::class.java))

    private fun scheduleSweep() {
        if (scheduler.getPendingJob(SWEEP_JOB) != null) {
            return
        }

        val job = JobInfo.Builder(SWEEP_JOB, ComponentName(context, SafetySweepJob::class.java))
            .setPeriodic(TimeUnit.MINUTES.toMillis(SWEEP_MINUTES))
            .setPersisted(true)
            .build()

        scheduler.schedule(job)
    }

    @Synchronized
    private fun observe() {
        if (observer != null) {
            return
        }

        val watching = object : ContentObserver(handler) {
            override fun onChange(selfChange: Boolean, uri: Uri?) {
                look(full = false)
            }
        }

        WATCHED.forEach { context.contentResolver.registerContentObserver(it, true, watching) }

        observer = watching
    }

    @Synchronized
    private fun watchFolders(folders: List<File>) {
        folderWatch?.stopWatching()
        folderWatch = null

        if (folders.isEmpty() || observer == null) {
            return
        }

        val watching = object : FileObserver(folders, FOLDER_EVENTS) {
            override fun onEvent(event: Int, path: String?) {
                lookAgainSoon(FOLDER_QUIET_MS)
            }
        }

        watching.startWatching()
        folderWatch = watching
    }

    /** One full look after `delayMs`, however often it's asked for meanwhile. */
    private fun lookAgainSoon(delayMs: Long) {
        handler.removeCallbacks(walk)
        handler.postDelayed(walk, delayMs)
    }

    private companion object {
        const val TAG = "OptiGate"
        const val THREAD = "safety-media-observer"
        const val TRIGGER_JOB = 53411
        const val SWEEP_JOB = 53412
        const val SETUP_JOB = 53413
        const val VIDEO_PLUGGED_JOB = 53414
        const val VIDEO_WIFI_JOB = 53415
        const val UPDATE_DELAY_MS = 500L
        const val MAX_DELAY_MS = 3_000L
        const val SWEEP_MINUTES = 15L
        const val FOLDER_QUIET_MS = 2_000L

        /** While an item is held or a hidden file settles (GoneHold, HiddenFile). */
        const val FOLLOW_UP_MS = 5_000L

        /** A file finished, moved in, or went. */
        const val FOLDER_EVENTS = FileObserver.CLOSE_WRITE or FileObserver.MOVED_TO or
            FileObserver.DELETE or FileObserver.MOVED_FROM

        val VIDEO_JOBS = listOf(VIDEO_PLUGGED_JOB, VIDEO_WIFI_JOB)

        val WATCHED: List<Uri> = listOf(
            MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY),
            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY),
        )
    }
}
