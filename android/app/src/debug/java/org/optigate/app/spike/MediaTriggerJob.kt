package org.optigate.app.spike

import android.app.job.JobParameters
import android.app.job.JobService

/** Woken by Android when the image or video index changes. */
class MediaTriggerJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            Reconciler.of(this).run(MediaWatch.TRIGGER)
            MediaWatch(applicationContext).scheduleTrigger()
            jobFinished(params, false)
        }.start()

        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
