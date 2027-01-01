package org.optigate.app.spike

import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.ComponentName
import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.HandlerThread
import java.util.concurrent.TimeUnit

/**
 * The three ways the design finds new media (section 4.2), so the spike
 * can time each: an observer while the process lives, a content-trigger
 * job, and a periodic sweep. Each wakes the same reconciliation.
 */
class MediaWatch(private val context: Context) {

    private val scheduler = context.getSystemService(JobScheduler::class.java)

    fun start() {
        observe()
        scheduleTrigger()
        scheduleSweep()

        Reconciler.of(context).run(BUTTON)
    }

    fun stop() {
        observer?.let { context.contentResolver.unregisterContentObserver(it) }
        observer = null

        scheduler.cancel(TRIGGER_JOB)
        scheduler.cancel(SWEEP_JOB)
    }

    fun watching(): Boolean = scheduler.getPendingJob(SWEEP_JOB) != null

    /** A content-trigger job fires once, so it is scheduled again after every run. */
    fun scheduleTrigger() {
        val builder = JobInfo.Builder(TRIGGER_JOB, ComponentName(context, MediaTriggerJob::class.java))
            .setTriggerContentUpdateDelay(UPDATE_DELAY_MS)
            .setTriggerContentMaxDelay(MAX_DELAY_MS)

        MediaCatalog.WATCHED.forEach {
            builder.addTriggerContentUri(JobInfo.TriggerContentUri(it, JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
        }

        scheduler.schedule(builder.build())
    }

    private fun scheduleSweep() {
        val job = JobInfo.Builder(SWEEP_JOB, ComponentName(context, SweepJob::class.java))
            .setPeriodic(TimeUnit.MINUTES.toMillis(SWEEP_MINUTES))
            .setPersisted(true)
            .build()

        scheduler.schedule(job)
    }

    private fun observe() {
        if (observer != null) {
            return
        }

        val thread = HandlerThread(OBSERVER_THREAD).apply { start() }

        val reconciler = Reconciler.of(context)

        val watching = object : ContentObserver(Handler(thread.looper)) {
            override fun onChange(selfChange: Boolean, uri: Uri?) {
                reconciler.run(OBSERVER)
            }
        }

        MediaCatalog.WATCHED.forEach { context.contentResolver.registerContentObserver(it, true, watching) }

        observer = watching
    }

    companion object {
        const val OBSERVER = "observer"
        const val TRIGGER = "trigger"
        const val SWEEP = "sweep"
        const val BUTTON = "button"

        private const val TRIGGER_JOB = 53401
        private const val SWEEP_JOB = 53402
        private const val UPDATE_DELAY_MS = 500L
        private const val MAX_DELAY_MS = 3000L
        private const val SWEEP_MINUTES = 15L
        private const val OBSERVER_THREAD = "spike-media-observer"

        // Lives as long as the process; the jobs cover the time after it dies.
        private var observer: ContentObserver? = null
    }
}
