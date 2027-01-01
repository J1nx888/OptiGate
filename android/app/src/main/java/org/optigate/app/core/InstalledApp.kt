package org.optigate.app.core

import org.json.JSONObject

/**
 * One launchable app as the phone reports it (POST /managed/api/v1/apps).
 * Preloaded apps came with the phone and can only be hidden; Android
 * refuses to pause some apps, which are then always allowed.
 */
class InstalledApp(
    val packageName: String,
    val label: String,
    val preloaded: Boolean,
    val pausable: Boolean,
) {

    init {
        require(packageName.isNotEmpty() && packageName.length <= MAX_PACKAGE) { "bad package name" }
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put("package", packageName)
            .put("label", label.take(MAX_LABEL))
            .put("preloaded", preloaded)
            .put("pausable", pausable)

    companion object {
        private const val MAX_PACKAGE = 255
        private const val MAX_LABEL = 100

        /** The package names of the apps Android will pause. */
        fun pausable(apps: List<InstalledApp>): Set<String> = apps.filter { it.pausable }.map { it.packageName }.toSet()
    }
}
