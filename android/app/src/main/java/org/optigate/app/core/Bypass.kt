package org.optigate.app.core

import org.json.JSONObject

/**
 * One emergency bypass: a parent typed a code in Parent options while the
 * box was down, and the phone's traffic left the tunnel for a backup
 * filter. `untilMs` null means until the box answers again. `endMs` and
 * `ending` are set together, once it ended.
 */
class Bypass(
    val startMs: Long,
    val untilMs: Long?,
    val code: UnlockCode,
    val endMs: Long? = null,
    val ending: Ending? = null,
) {

    init {
        require(startMs > 0) { "a bypass starts at a positive time" }
        require(untilMs == null || untilMs > startMs) { "a bypass ends after it starts" }
        require((endMs == null) == (ending == null)) { "an end time comes with how it ended" }
        require(endMs == null || endMs >= startMs) { "a bypass ends after it starts" }
    }

    /** How a bypass ended, as the box's Events name it. */
    enum class Ending(val wire: String) {
        BOX_BACK("box_back"),
        TIME_UP("time_up"),
        ON_PHONE("phone"),
        FROM_DASHBOARD("dashboard"),
        REMOVED("removed"),
    }

    fun active(): Boolean = ending == null

    fun untilBack(): Boolean = untilMs == null

    /** A timed bypass whose time is up and that hasn't ended yet. */
    fun dueAt(nowMs: Long): Boolean = active() && untilMs != null && nowMs >= untilMs

    fun ended(atMs: Long, how: Ending): Bypass {
        check(active()) { "this bypass already ended" }

        return Bypass(startMs, untilMs, code, maxOf(atMs, startMs), how)
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put(START, startMs)
            .put(UNTIL, untilMs ?: JSONObject.NULL)
            .put(CODE, code.wire)
            .put(END, endMs ?: JSONObject.NULL)
            .put(ENDING, ending?.wire ?: JSONObject.NULL)

    companion object {
        private const val START = "start_ms"
        private const val UNTIL = "until_ms"
        private const val CODE = "code"
        private const val END = "end_ms"
        private const val ENDING = "ending"

        /** What toJson() wrote; throws on anything else. */
        fun from(json: JSONObject): Bypass =
            Bypass(
                startMs = json.getLong(START),
                untilMs = if (json.isNull(UNTIL)) null else json.getLong(UNTIL),
                code = UnlockCode.of(json.getString(CODE)),
                endMs = if (json.isNull(END)) null else json.getLong(END),
                ending = if (json.isNull(ENDING)) null else ending(json.getString(ENDING)),
            )

        private fun ending(wire: String): Ending =
            Ending.values().firstOrNull { it.wire == wire } ?: throw IllegalArgumentException("unknown ending")
    }
}
