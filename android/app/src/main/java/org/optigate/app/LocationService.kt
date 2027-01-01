package org.optigate.app

import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.location.LocationRequest
import android.os.Build
import android.os.CancellationSignal
import android.os.IBinder
import android.util.Log
import org.optigate.app.core.LocationFix
import org.optigate.app.device.LocationNotice
import org.optigate.app.device.LocationStore

/**
 * Keeps the phone's position while sharing is on (internal #532): a low-power
 * one (Wi-Fi and cell towers) every few minutes, for the next check-in.
 * Started with REFRESH or LOCATE it also looks for a fresh GPS position
 * once, then lets GPS go off again; LOCATE then checks in with it. GPS
 * held on all the time used most of the battery (Test-S23, 2026-11-24).
 * Uses Android's own location, so no third party is involved. A
 * foreground service: Android's notice shows the child that location is
 * shared.
 */
class LocationService : Service() {

    private lateinit var location: LocationManager

    private lateinit var store: LocationStore

    private val listener = LocationListener { found(it) }

    private var listening = false

    private var looking: CancellationSignal? = null

    // The Locate now to answer when the GPS look in progress ends, or null.
    private var answering: Long? = null

    override fun onCreate() {
        super.onCreate()

        location = getSystemService(LocationManager::class.java)
        store = LocationStore((application as OptiGateApp).storage.context)
    }

    /**
     * Started with startForegroundService, so it goes to the foreground
     * first whatever happens next; Android ends the app otherwise.
     */
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            startForeground(LocationNotice.ID, LocationNotice(this).build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        } catch (e: SecurityException) {
            // Restarted by Android after sharing was turned off: the permission is gone.
            Log.w(TAG, "location service without permission", e)
            stopSelf()
            return START_NOT_STICKY
        }

        if (!store.plan().share) {
            stopSelf()
            return START_NOT_STICKY
        }

        if (!listening) {
            listen()
        }

        when (intent?.action) {
            LOCATE -> store.wanted()?.let { look(it) }
            REFRESH -> look(null)
        }

        return START_STICKY
    }

    override fun onDestroy() {
        location.removeUpdates(listener)
        listening = false
        looking?.cancel()
        looking = null
        answering = null

        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    /** The last positions Android already has, then low-power updates from one provider. */
    private fun listen() {
        try {
            for (provider in PROVIDERS.filter { location.allProviders.contains(it) }) {
                location.getLastKnownLocation(provider)?.let { found(it) }
            }

            val provider = LOW_POWER_PROVIDERS.firstOrNull { location.allProviders.contains(it) }

            if (provider != null) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    val request = LocationRequest.Builder(INTERVAL_MS)
                        .setQuality(LocationRequest.QUALITY_BALANCED_POWER_ACCURACY)
                        .build()
                    location.requestLocationUpdates(provider, request, mainExecutor, listener)
                } else {
                    location.requestLocationUpdates(provider, INTERVAL_MS, ANY_DISTANCE_M, listener, mainLooper)
                }
            }

            listening = true
        } catch (e: SecurityException) {
            // Sharing was turned off between the start and now: the permission is gone.
            Log.w(TAG, "no location permission", e)
            stopSelf()
        }
    }

    /**
     * One fresh position, GPS first; `wanted` is the Locate now it answers,
     * or null for the regular GPS position. One look at a time: a Locate
     * now during a regular look is answered when it ends. The tunnel runs
     * in this process, so nothing here may crash it: whatever goes wrong,
     * the last position answers instead.
     */
    private fun look(wanted: Long?) {
        if (wanted != null) {
            answering = wanted
        }

        if (looking != null) {
            return
        }

        val provider = FRESH_PROVIDERS.firstOrNull { location.allProviders.contains(it) }

        if (provider == null) {
            done()
            return
        }

        val cancel = CancellationSignal()
        looking = cancel

        try {
            // Android ends the wait itself after about 30 seconds, with no position.
            location.getCurrentLocation(provider, cancel, mainExecutor) { looked(cancel, it) }
        } catch (e: SecurityException) {
            Log.w(TAG, "no location permission for a fresh position", e)
            looking = null
            done()
        } catch (e: RuntimeException) {
            Log.w(TAG, "couldn't ask for a fresh position", e)
            looking = null
            done()
        }
    }

    /** `reading` is null when none came in time: the last position answers instead. */
    private fun looked(cancel: CancellationSignal, reading: Location?) {
        if (looking !== cancel) {
            return
        }

        looking = null

        try {
            reading?.let { found(it) }
        } catch (e: RuntimeException) {
            Log.w(TAG, "the fresh position couldn't be kept", e)
        }

        done()
    }

    /** A Locate now waiting on this look: the phone checks in now with its newest position. */
    private fun done() {
        val wanted = answering ?: return
        answering = null

        store.saveAnswered(wanted)
        (application as OptiGateApp).phone.located()
    }

    /** Several providers report; only a newer position replaces the last. */
    private fun found(reading: Location) {
        val fix = LocationFix.of(
            reading.latitude, reading.longitude, reading.accuracy, reading.time, reading.provider ?: UNKNOWN,
        ) ?: return

        if (fix.replaces(store.fix(), System.currentTimeMillis())) {
            store.saveFix(fix)
        }
    }

    companion object {
        /** Starts the service to answer a Locate now. */
        const val LOCATE = "org.optigate.app.LOCATE"

        /** Starts the service to look for the regular GPS position (core/GpsFixDue). */
        const val REFRESH = "org.optigate.app.REFRESH"

        private const val TAG = "OptiGate"
        private const val UNKNOWN = "unknown"

        /** Every check-in has a recent position. */
        private const val INTERVAL_MS = 5 * 60 * 1000L

        private const val ANY_DISTANCE_M = 0f

        /** Where the last known positions come from. */
        private val PROVIDERS = listOf(
            LocationManager.FUSED_PROVIDER,
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
        )

        /** The steady updates: never GPS, which stays on while asked. The fused provider where there is one. */
        private val LOW_POWER_PROVIDERS = listOf(
            LocationManager.FUSED_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
        )

        /** A fresh position comes from GPS where there is one (no cell service on some phones). */
        private val FRESH_PROVIDERS = listOf(
            LocationManager.GPS_PROVIDER,
            LocationManager.FUSED_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
        )
    }
}
