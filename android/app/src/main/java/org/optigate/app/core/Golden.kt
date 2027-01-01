package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/** golden.json, written by convert.py: each model's output on the synthetic image, and the text models' cases. */
class Golden(text: String) {

    private val json = JSONObject(text)

    fun values(model: String, key: String): List<Double>? {
        val entry = json.optJSONObject(model) ?: return null

        return entry.getJSONArray(key).toDoubles()
    }

    /** The abuse model's cases: each text's tokens and logits. */
    fun hapCases(): List<Case> = cases(HAP, LOGITS)

    /** The phone filter's cases: each text's tokens and embedding. */
    fun signsCases(): List<Case> = cases(SIGNS, EMBEDDING)

    private fun cases(model: String, output: String): List<Case> {
        val cases = json.optJSONObject(model)?.getJSONArray(CASES) ?: return emptyList()

        return (0 until cases.length()).map { index ->
            val case = cases.getJSONObject(index)

            val ids = case.getJSONArray("ids")

            Case(case.getString("text"), (0 until ids.length()).map { ids.getInt(it) }, case.getJSONArray(output).toDoubles())
        }
    }

    private fun JSONArray.toDoubles(): List<Double> = (0 until length()).map { getDouble(it) }

    /** One text, its token ids, and what the model outputs for them. */
    class Case(val text: String, val ids: List<Int>, val output: List<Double>)

    companion object {
        const val FILE = "golden.json"

        private const val HAP = "hap"
        private const val SIGNS = "signs"
        private const val CASES = "cases"
        private const val LOGITS = "logits"
        private const val EMBEDDING = "embedding"
    }
}
