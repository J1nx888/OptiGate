package org.optigate.app.spike

/**
 * The chat apps and browsers the spike looks at (design note 12.2 #7 and #8, 12.5). Nothing
 * from any other app is read or logged.
 */
object WatchedApps {

    val PACKAGES: List<String> = listOf(
        "com.google.android.apps.messaging",
        "com.whatsapp",
        "com.instagram.android",
        "com.snapchat.android",
        "com.discord",
        "com.zhiliaoapp.musically",
        "com.roblox.client",
        "com.android.chrome",
        "com.google.android.googlequicksearchbox",
        "com.sec.android.app.sbrowser",
    )

    /** Logged text is cut to this many characters: enough to see what an app exposes. */
    const val SAMPLE_CHARS = 80

    fun watched(packageName: CharSequence?): Boolean = packageName?.toString() in PACKAGES

    fun sample(text: CharSequence?): String = text?.toString().orEmpty().take(SAMPLE_CHARS)
}
