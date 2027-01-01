package org.optigate.app.device

import org.optigate.app.core.CaCertificate

/** Installs a CA for the browser and apps that trust the phone's CAs; false when Android won't. */
interface CaInstaller {

    fun installCa(ca: CaCertificate): Boolean
}

/**
 * The box's CA among the phone's own. Without it only decrypted sites show
 * a warning, so one Android won't install never stops the tunnel,
 * approvals, limits or updates (internal #819): it is shown on the app's screen
 * and tried again at every check-in.
 */
class PhoneCa(private val installer: CaInstaller, private val log: ReportLog) {

    /** Whether it is installed now, or was before. */
    fun install(ca: CaCertificate): Boolean {
        val installed = installer.installCa(ca)

        if (!installed) {
            log.caRefused()
        }

        return installed
    }
}
