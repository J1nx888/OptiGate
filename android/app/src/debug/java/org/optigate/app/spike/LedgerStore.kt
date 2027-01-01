package org.optigate.app.spike

import java.io.File
import org.json.JSONArray
import org.json.JSONObject

/** Keeps the media ledger between runs, as one JSON file. */
class LedgerStore(private val file: File) {

    fun read(): MediaLedger {
        if (!file.exists()) {
            return MediaLedger.EMPTY
        }

        val json = JSONObject(file.readText())

        return MediaLedger(
            version = json.getString(VERSION),
            generation = json.getLong(GENERATION),
            known = keys(json.getJSONArray(KNOWN)),
            // A ledger written before pending items were tracked has none.
            pending = keys(json.optJSONArray(PENDING) ?: JSONArray()),
        )
    }

    fun write(ledger: MediaLedger) {
        val json = JSONObject()
            .put(VERSION, ledger.version)
            .put(GENERATION, ledger.generation)
            .put(KNOWN, JSONArray(ledger.known.toList()))
            .put(PENDING, JSONArray(ledger.pending.toList()))

        file.parentFile?.mkdirs()
        file.writeText(json.toString())
    }

    fun forget() {
        file.delete()
    }

    private fun keys(array: JSONArray): Set<String> = (0 until array.length()).map { array.getString(it) }.toSet()

    private companion object {
        const val VERSION = "version"
        const val GENERATION = "generation"
        const val KNOWN = "known"
        const val PENDING = "pending"
    }
}
