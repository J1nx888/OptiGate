package org.optigate.app.core

import org.json.JSONObject

/**
 * How one of safety scanning's models stands, for the heartbeat (internal #534,
 * design note 4.9): not yet checked since the app started, downloading
 * from the box (how far), loaded and passed its self-check, or failed and
 * why. Never silent: a failed model makes scanning degraded.
 */
class ModelState private constructor(
    val model: String,
    val kind: Kind,
    val reason: Reason? = null,
    private val received: Long? = null,
    private val size: Long? = null,
) {

    init {
        require((reason != null) == (kind == Kind.FAILED)) { "a failed model says why, and only a failed one" }
        require((received != null && size != null) == (kind == Kind.DOWNLOADING)) { "only a download says how far it got" }
        require(received == null || size == null || received in 0..size) { "more received than the file holds" }
    }

    enum class Kind(val key: String) {
        CHECKING("checking"),
        DOWNLOADING("downloading"),
        READY("ready"),
        FAILED("failed"),
    }

    enum class Reason(val key: String) {
        /** A file isn't the one the app pins. */
        MISMATCH("mismatch"),

        /** The model gave other values on the synthetic image than on the PC. */
        SELF_CHECK("self_check"),

        /** ONNX Runtime couldn't load it. */
        UNLOADABLE("unloadable"),
    }

    fun toJson(): JSONObject {
        val json = JSONObject().put("model", model).put("state", kind.key)

        reason?.let { json.put("reason", it.key) }
        received?.let { json.put("received", it) }
        size?.let { json.put("size", it) }

        return json
    }

    companion object {
        /**
         * Whether the phone reads words (slice 3c), reported like a model:
         * parents choose about words only for a phone that reads them.
         */
        fun reading(needed: Set<String>, models: List<ModelState>, list: Boolean): ModelState {
            val states = models.filter { it.model in needed }

            return when {
                !list -> failed(READING, Reason.MISMATCH)
                states.any { it.kind == Kind.FAILED } -> failed(READING, states.firstNotNullOf { it.reason })
                states.size == needed.size && states.all { it.kind == Kind.READY } -> ready(READING)
                else -> checking(READING)
            }
        }

        /** What the box's pages look for (spa/src/pages/devices/PhoneSafety.tsx). */
        const val READING = "ocr"

        fun checking(model: String) = ModelState(model, Kind.CHECKING)

        fun ready(model: String) = ModelState(model, Kind.READY)

        fun failed(model: String, reason: Reason) = ModelState(model, Kind.FAILED, reason)

        fun downloading(model: String, received: Long, size: Long) =
            ModelState(model, Kind.DOWNLOADING, received = received, size = size)
    }
}
