package org.optigate.app.core

/**
 * Whether a new video may be checked now (internal #534 step 4b; owner,
 * 2026-12-02): while the phone is plugged in or on Wi-Fi. The setup
 * scan's videos wait for the phone to be plugged in, as its photos do
 * (SetupGate).
 */
class VideoGate(private val plugged: () -> Boolean, private val onWifi: () -> Boolean) {

    fun open(): Boolean = plugged() || onWifi()
}
