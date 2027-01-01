package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * What a heartbeat says about safety scanning (internal #534,
 * the internal design notes 4.1 and 4.9): how it stands and, while
 * degraded, why, and how each model stands. A grant or a model that failed
 * is reported, never hidden.
 */
class SafetyReport(
    val state: State,
    val reasons: Set<Reason>,
    val backlog: SafetyBacklog? = null,
    val models: List<ModelState> = emptyList(),
    /** What each reader of texts and searches read (internal #535, design note 11.3). */
    val reads: ReadCounts? = null,
) {

    init {
        require(reasons.isEmpty() || state == State.DEGRADED) { "only degraded scanning has reasons" }
        require(state != State.DEGRADED || reasons.isNotEmpty()) { "degraded scanning says why" }
    }

    enum class State(val key: String) {
        SCANNING("scanning"),
        DEGRADED("degraded"),
        WAITING("waiting"),
        NO_PERMISSION("no_permission"),
        OFF("off"),
    }

    enum class Reason(val key: String) {
        /** All-files access was switched off: the hidden folders can't be read. */
        NO_ALL_FILES("no_all_files"),

        /** A model failed its check: photos wait for it. */
        MODEL_FAILED("model_failed"),

        /** The SMS database can't be read: texts aren't checked (internal #535). */
        NO_TEXTS("no_texts"),

        /** The screen reader for Google Messages is off: RCS and sent texts there, and its notifications, aren't read. */
        NO_SCREEN("no_screen"),
    }

    fun addTo(json: JSONObject) {
        json.put("safety_state", state.key)
            .put("safety_reasons", JSONArray(reasons.map { it.key }.sorted()))

        backlog?.addTo(json)

        if (state != State.OFF) {
            json.put("safety_models", JSONArray(models.map { it.toJson() }))
            reads?.addTo(json)
        }
    }

    companion object {
        val OFF = SafetyReport(State.OFF, emptySet())

        /**
         * While a parent has scanning on. No access is no permission, even
         * when only the read failed; without all-files access, or with a
         * model that failed, scanning is degraded. It is scanning once every
         * model photos wait for (`needed`) passed its check, and waiting while
         * one is still being checked or downloaded. `backlog`: null until the
         * phone was first unlocked. Text access that's missing in part
         * (`texts`, internal #535) is degraded too; `reads` go with any state.
         */
        fun of(
            access: MediaAccessState,
            backlog: SafetyBacklog? = null,
            models: List<ModelState> = emptyList(),
            needed: Set<String> = models.map { it.model }.toSet(),
            texts: TextAccessState? = null,
            reads: ReadCounts? = null,
        ): SafetyReport {
            if (!access.granted || !access.readable) {
                return SafetyReport(State.NO_PERMISSION, emptySet(), backlog, models, reads)
            }

            val reasons = buildSet {
                if (!access.allFiles) add(Reason.NO_ALL_FILES)
                if (models.any { it.kind == ModelState.Kind.FAILED }) add(Reason.MODEL_FAILED)

                if (texts != null) {
                    if (!texts.granted || !texts.readable) add(Reason.NO_TEXTS)
                    if (!texts.screen) add(Reason.NO_SCREEN)
                }
            }

            val ready = models.filter { it.kind == ModelState.Kind.READY }.map { it.model }

            val scanning = needed.isNotEmpty() && ready.containsAll(needed)

            return when {
                reasons.isNotEmpty() -> SafetyReport(State.DEGRADED, reasons, backlog, models, reads)
                scanning -> SafetyReport(State.SCANNING, emptySet(), backlog, models, reads)
                else -> SafetyReport(State.WAITING, emptySet(), backlog, models, reads)
            }
        }
    }
}
