package org.optigate.app.core

/**
 * The apps that skip the tunnel and its lockdown, so nothing filters or
 * reports what they send themselves. The apps they show stay in the tunnel.
 */
class OutsideApps(private val installed: (String) -> Boolean) {

    /** Only those on the phone: Android refuses the VPN settings over one that isn't. */
    fun present(): Set<String> = PACKAGES.filter(installed).toSet()

    companion object {
        /** Refuses to start while it is in a VPN (communication error 21). */
        const val ANDROID_AUTO = "com.google.android.projection.gearhead"

        private val PACKAGES = listOf(ANDROID_AUTO)
    }
}
