package org.optigate.app.device

import android.content.Context
import android.os.UserManager
import android.util.Log
import java.io.File

/**
 * Where the app keeps its settings: device-protected storage (internal #513), so
 * the tunnel and the reports can start after the phone restarts, before
 * anyone unlocks it. Android keeps ordinary (credential-encrypted)
 * storage locked until the first unlock, and with always-on and lockdown
 * that meant no protection and no internet at all until then.
 *
 * Device-protected storage is encrypted with a key bound to the device,
 * not to the user's PIN. The keys that matter stay in the Keystore either
 * way: the tunnel key is kept encrypted under a Keystore key, the signing
 * key never leaves it (the internal design notes, "Before the
 * first unlock").
 */
class DeviceStorage(private val app: Context) {

    /** The context every store reads and writes through. */
    val context: Context = app.createDeviceProtectedStorageContext()

    private val users = app.getSystemService(UserManager::class.java)

    fun unlocked(): Boolean = users.isUserUnlocked

    /**
     * Moves settings left in ordinary storage by a version before this one;
     * only possible once the phone has been unlocked. True when it moved any.
     * A file that won't move is logged, never thrown: this runs as the
     * process starts, and a crash there would loop with the phone offline.
     */
    fun moveLeftovers(): Boolean {
        if (!unlocked()) {
            return false
        }

        val names = File(app.dataDir, PREFERENCES_DIR).list { _, name -> name.endsWith(XML) }.orEmpty()

        return names.count { file ->
            context.moveSharedPreferencesFrom(app, file.removeSuffix(XML)).also { moved ->
                if (!moved) {
                    Log.w(TAG, "settings $file weren't moved to device-protected storage")
                }
            }
        } > 0
    }

    private companion object {
        const val TAG = "OptiGate"
        const val PREFERENCES_DIR = "shared_prefs"
        const val XML = ".xml"
    }
}
