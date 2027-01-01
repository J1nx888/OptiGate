package org.optigate.app.core

import org.json.JSONObject

/**
 * One time in single-app mode (internal #716): the phone's owner pinned the
 * phone to one app to hand it to a younger child. It has no timer, so it
 * lasts until it ends; `endMs` and `ending` are set together then.
 */
class SingleApp(
    val packageName: String,
    val startMs: Long,
    val endMs: Long? = null,
    val ending: Ending? = null,
) {

    init {
        require(packageName.isNotEmpty() && packageName.length <= MAX_PACKAGE) { "bad package name" }
        require(startMs > 0) { "single-app mode starts at a positive time" }
        require((endMs == null) == (ending == null)) { "an end time comes with how it ended" }
        require(endMs == null || endMs >= startMs) { "single-app mode ends after it starts" }
    }

    /**
     * How it ended, as the box's Events name it. `awayFromOwner`: no one
     * who may use the phone ended it, so the younger child may still hold
     * it, and the screen locks.
     */
    enum class Ending(val wire: String, val awayFromOwner: Boolean) {
        /** The phone's owner, with the phone's own PIN or fingerprint. */
        ON_PHONE("phone", false),

        /** A parent, with the parent code in Parent options. */
        PARENT("parent", false),

        /** A parent, with the device page's End. */
        FROM_DASHBOARD("dashboard", true),

        /** A parent's pause or lock, bedtime, downtime or a limit paused the app. */
        PAUSED("paused", true),

        /** Android left it: the phone restarted, or the pinned screen didn't open. */
        STOPPED("stopped", false),

        REMOVED("removed", false),
    }

    fun active(): Boolean = ending == null

    fun ended(atMs: Long, how: Ending): SingleApp {
        check(active()) { "single-app mode already ended" }

        return SingleApp(packageName, startMs, maxOf(atMs, startMs), how)
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put(PACKAGE, packageName)
            .put(START, startMs)
            .put(END, endMs ?: JSONObject.NULL)
            .put(ENDING, ending?.wire ?: JSONObject.NULL)

    companion object {
        private const val MAX_PACKAGE = 255
        private const val PACKAGE = "package"
        private const val START = "start_ms"
        private const val END = "end_ms"
        private const val ENDING = "ending"

        /** What toJson() wrote; throws on anything else. */
        fun from(json: JSONObject): SingleApp =
            SingleApp(
                packageName = json.getString(PACKAGE),
                startMs = json.getLong(START),
                endMs = if (json.isNull(END)) null else json.getLong(END),
                ending = if (json.isNull(ENDING)) null else ending(json.getString(ENDING)),
            )

        private fun ending(wire: String): Ending =
            Ending.values().firstOrNull { it.wire == wire } ?: throw IllegalArgumentException("unknown ending")
    }
}
