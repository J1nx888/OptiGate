package org.optigate.app.spike

import android.content.Context
import android.util.Log
import org.json.JSONObject

/**
 * One reconciliation: reads the media index, compares it with the ledger
 * and logs what appeared (with how long after it was added) and what
 * vanished. `source` says what woke it: observer, trigger, sweep or button.
 */
class Reconciler(
    private val catalog: MediaCatalog,
    private val store: LedgerStore,
    private val log: SpikeLog,
) {

    fun run(source: String) {
        synchronized(LOCK) {
            try {
                reconcile(source)
            } catch (failure: RuntimeException) {
                Log.w(TAG, "spike reconciliation failed", failure)
                log.append(SpikeLog.MEDIA, JSONObject().put(KIND, "error").put(SOURCE, source).put("error", failure.toString()))
            }
        }
    }

    fun reset() {
        synchronized(LOCK) {
            store.forget()
        }
    }

    private fun reconcile(source: String) {
        val startMs = System.currentTimeMillis()

        val ledger = store.read()

        val change = ledger.reconcile(catalog.version(), catalog.all())

        store.write(change.next)

        if (!change.baseline) {
            change.added.forEach { log.append(SpikeLog.MEDIA, added(source, it, startMs)) }
            change.ready.forEach { log.append(SpikeLog.MEDIA, ready(source, it, startMs)) }
            change.removed.forEach { log.append(SpikeLog.MEDIA, JSONObject().put(KIND, "removed").put(SOURCE, source).put("key", it)) }
        }

        log.append(
            SpikeLog.MEDIA,
            JSONObject()
                .put(KIND, "run")
                .put(SOURCE, source)
                .put("baseline", change.baseline)
                .put("resynced", change.resynced)
                .put("items", change.next.known.size)
                .put("added", change.added.size)
                .put("ready", change.ready.size)
                .put("removed", change.removed.size)
                .put("generation", change.next.generation)
                .put("durationMs", System.currentTimeMillis() - startMs),
        )
    }

    private fun added(source: String, item: MediaItem, seenMs: Long): JSONObject =
        JSONObject()
            .put(KIND, ADDED)
            .put(SOURCE, source)
            .put("key", item.key)
            .put("relativePath", item.relativePath)
            .put("ownerPackage", item.ownerPackage)
            .put("mimeType", item.mimeType)
            .put("sizeBytes", item.sizeBytes)
            .put("trashed", item.trashed)
            .put("pending", item.pending)
            .put("generation", item.generation)
            .put(LATENCY, (seenMs - item.addedMs).coerceAtLeast(0))

    /** An item first seen while still being written, now finished: when a scanner could read it. */
    private fun ready(source: String, item: MediaItem, seenMs: Long): JSONObject =
        JSONObject()
            .put(KIND, READY)
            .put(SOURCE, source)
            .put("key", item.key)
            .put("sizeBytes", item.sizeBytes)
            .put(LATENCY, (seenMs - item.addedMs).coerceAtLeast(0))

    companion object {
        const val KIND = "kind"
        const val SOURCE = "source"
        const val ADDED = "added"
        const val READY = "ready"
        const val LATENCY = "latencyMs"

        private const val TAG = "OptiGate"
        private val LOCK = Any()

        fun of(context: Context): Reconciler {
            val log = SpikeLog.of(context)

            return Reconciler(MediaCatalog(context.applicationContext), LedgerStore(log.file(SpikeLog.LEDGER)), log)
        }
    }
}
