package org.optigate.app.spike

import android.app.job.JobParameters
import android.app.job.JobService

/**
 * The periodic sweep (every 15 minutes, survives a restart). It also puts
 * the content trigger back after a restart, and turns the spike's
 * listener and accessibility service back on if they were switched off.
 */
class SweepJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            Reconciler.of(this).run(MediaWatch.SWEEP)
            MediaWatch(applicationContext).scheduleTrigger()
            ServiceKeeper(applicationContext, SpikeLog.of(this)).restore(MediaWatch.SWEEP)
            jobFinished(params, false)
        }.start()

        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
