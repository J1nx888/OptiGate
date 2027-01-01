package org.optigate.app

import android.app.job.JobParameters
import android.app.job.JobService

/**
 * Started by Android once the phone charges while the 60-day setup scan
 * has photos left (internal #534 slice 3e), or once it charges or joins Wi-Fi
 * while new videos wait (step 4b).
 */
class SafetySetupJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        (application as OptiGateApp).phone.mediaChanged { jobFinished(params, false) }

        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
