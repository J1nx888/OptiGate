package org.optigate.app

import android.app.job.JobParameters
import android.app.job.JobService

/**
 * Safety scanning's sweep every 15 minutes (internal #534): a full look, the
 * hidden folders included, and the other watchers put back if they
 * stopped.
 */
class SafetySweepJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        (application as OptiGateApp).phone.mediaSweep { jobFinished(params, false) }

        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
