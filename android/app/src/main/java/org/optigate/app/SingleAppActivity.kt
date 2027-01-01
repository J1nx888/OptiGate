package org.optigate.app

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.biometrics.BiometricManager.Authenticators
import android.hardware.biometrics.BiometricPrompt
import android.os.Bundle
import android.os.CancellationSignal
import android.util.Log
import org.optigate.app.core.SingleApp
import org.optigate.app.device.Phone
import org.optigate.app.ui.ButtonStyle
import org.optigate.app.ui.Tone

/**
 * The single-app screen (internal #716). MainActivity opens it with the pin on,
 * and it opens the app; while the mode is on it is also the phone's home
 * screen, so Back out of the app and the Home button land here. It goes
 * back to the app, opens the dialer, and ends the mode with the phone's
 * own PIN or fingerprint; a parent's code ends it in Parent options.
 */
class SingleAppActivity : Activity() {

    private lateinit var phone: Phone

    private var asking = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        phone = (application as OptiGateApp).phone

        if (savedInstanceState == null && intent.getBooleanExtra(OPEN_APP, false)) {
            phone.singleApp()?.let { openApp(it) }
        }
    }

    override fun onResume() {
        super.onResume()
        render()
    }

    private fun render() {
        val on = phone.singleApp()

        if (on == null) {
            finish()
            return
        }

        val name = label(on.packageName)
        val page = Page(this)
        val column = page.column

        column.title(getString(R.string.single_app_title))
        column.banner(Tone.INFO, getString(R.string.single_app_on, name))
        column.button(getString(R.string.single_app_open, name)) { openApp(on) }
        column.button(getString(R.string.single_app_call), ButtonStyle.TONAL) { open(Intent(Intent.ACTION_DIAL)) }
        column.button(getString(R.string.single_app_end), ButtonStyle.TONAL, enabled = !asking) { askToEnd() }
        column.caption(getString(R.string.single_app_parent_note))
        column.button(getString(R.string.single_app_parent), ButtonStyle.TEXT) {
            open(Intent(this, MainActivity::class.java))
        }
        page.show()
    }

    private fun openApp(on: SingleApp) {
        packageManager.getLaunchIntentForPackage(on.packageName)?.let { open(it) }
    }

    private fun open(intent: Intent) {
        try {
            startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: ActivityNotFoundException) {
            Log.w(TAG, "single-app mode: nothing to open", e)
        }
    }

    /** Android's own prompt: the owner's PIN, pattern, password or fingerprint. */
    private fun askToEnd() {
        asking = true
        render()

        BiometricPrompt.Builder(this)
            .setTitle(getString(R.string.single_app_end))
            .setAllowedAuthenticators(Authenticators.BIOMETRIC_STRONG or Authenticators.DEVICE_CREDENTIAL)
            .build()
            .authenticate(CancellationSignal(), mainExecutor, Answer())
    }

    private inner class Answer : BiometricPrompt.AuthenticationCallback() {

        override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
            phone.endSingleAppOnPhone { asked() }
        }

        override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
            asked()
        }
    }

    private fun asked() {
        asking = false

        if (!isDestroyed) {
            render()
        }
    }

    private fun label(packageName: String): CharSequence =
        try {
            packageManager.getApplicationLabel(packageManager.getApplicationInfo(packageName, 0))
        } catch (e: PackageManager.NameNotFoundException) {
            packageName
        }

    companion object {
        /** Set by MainActivity: open the app once, right after the pin starts. */
        const val OPEN_APP = "open_app"

        /** The manifest's alias that is the home screen while the mode is on. */
        const val HOME_ALIAS = "org.optigate.app.SingleAppHome"

        private const val TAG = "OptiGate"
    }
}
