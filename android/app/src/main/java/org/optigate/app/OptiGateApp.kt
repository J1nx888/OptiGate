package org.optigate.app

import android.app.Application
import com.wireguard.android.backend.GoBackend
import org.optigate.app.device.DeviceStorage
import org.optigate.app.device.Phone

/**
 * Starts protection and reports whenever Android starts the app's process,
 * also right after a restart, before anyone unlocks the phone (internal #513).
 */
class OptiGateApp : Application() {

    lateinit var phone: Phone
        private set

    lateinit var storage: DeviceStorage
        private set

    override fun onCreate() {
        super.onCreate()

        storage = DeviceStorage(this)
        storage.moveLeftovers()

        phone = Phone(storage.context, this)
        GoBackend.setAlwaysOnCallback { phone.tunnelWanted() }
        phone.start()
    }
}
