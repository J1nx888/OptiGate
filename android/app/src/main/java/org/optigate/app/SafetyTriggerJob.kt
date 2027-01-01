package org.optigate.app

import android.app.job.JobParameters
import android.app.job.JobService

/** Started by Android when the photo or video index changes (internal #534), also after the process died. */
class SafetyTriggerJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        (application as OptiGateApp).phone.mediaChanged { jobFinished(params, false) }

        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
