package org.optigate.app.core

/**
 * The apps Android refused to pause, each tied to the install it refused
 * (internal #463). Such an app is always allowed, so a mark must not outlive
 * that install: the app installed again is tried again, and a refusal for
 * a package that isn't installed, as during a reinstall, isn't kept.
 *
 * `installedAt` answers when a package was first installed, or null when
 * it isn't installed.
 */
class UnpausableApps private constructor(private val marks: Map<String, Long>) {

    /** The marked apps still on the install that was refused. */
    fun packages(installedAt: (String) -> Long?): Set<String> = current(installedAt).keys

    /** These marks and `refused`, leaving out packages not installed and marks for an earlier install. */
    fun plus(refused: Set<String>, installedAt: (String) -> Long?): UnpausableApps {
        val added = refused.mapNotNull { pkg -> installedAt(pkg)?.let { pkg to it } }.toMap()
        return UnpausableApps(current(installedAt) + added)
    }

    /** As kept in preferences: one "package@firstInstallMs" each. */
    fun toStrings(): Set<String> = marks.map { (pkg, at) -> "$pkg$SEPARATOR$at" }.toSet()

    private fun current(installedAt: (String) -> Long?): Map<String, Long> =
        marks.filter { (pkg, at) -> installedAt(pkg) == at }

    companion object {
        // Package names never contain it.
        private const val SEPARATOR = '@'

        /** A mark that can't be read, such as one kept before marks had an install time, is dropped: that app is tried again. */
        fun from(strings: Set<String>): UnpausableApps =
            UnpausableApps(
                strings.mapNotNull { text ->
                    val pkg = text.substringBeforeLast(SEPARATOR, "")
                    val at = text.substringAfterLast(SEPARATOR, "").toLongOrNull()
                    if (pkg.isEmpty() || at == null) null else pkg to at
                }.toMap(),
            )
    }
}
