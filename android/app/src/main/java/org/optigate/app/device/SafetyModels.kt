package org.optigate.app.device

import java.io.IOException
import org.optigate.app.core.BoxError
import org.optigate.app.core.DownloadChunks
import org.optigate.app.core.ModelFile
import org.optigate.app.core.ModelManifest
import org.optigate.app.core.ModelState

/**
 * Safety scanning's models on the phone (internal #534, design note 4.9), while
 * scanning is on. Each is checked once per start of the app (ModelCheck);
 * those from the box are downloaded first, in ranges, one request at a
 * time on the phone's work thread (`later`), resumed where they stopped,
 * so check-ins never wait behind a download. A range that doesn't arrive
 * is asked for again after a pause that doubles; a whole file that isn't
 * as pinned, or fails its check, is deleted and downloaded again after a
 * pause of its own, so a model that keeps failing isn't fetched over and
 * over. An older version goes only once every box model passed. Every
 * heartbeat carries each model's state. Each time one becomes ready,
 * `readied` is told: photos may be waiting for it.
 *
 * Not thread-safe: the phone's work thread only.
 */
class SafetyModels(
    private val manifest: () -> ModelManifest,
    private val check: (ModelManifest, String) -> ModelState,
    private val store: ModelStore,
    private val fetch: (ModelFile, LongRange) -> ByteArray,
    private val later: (Long, () -> Unit) -> Unit,
    private val log: (String, Throwable?) -> Unit,
    private val readied: () -> Unit = {},
) {

    private enum class Outcome { GOT, INTERRUPTED, NOT_AS_PINNED }

    private val decided = mutableMapOf<String, ModelState>()

    private var read: ModelManifest? = null

    private var wanted = false

    /** The models that passed their check. Read from the media watch's thread. */
    @Volatile
    private var ready: Set<String> = emptySet()

    private var queued = false

    /** Before a range is asked for again. */
    private var retryMs = FIRST_PAUSE_MS

    /** Before a whole file is downloaded again. */
    private var refetchMs = FIRST_PAUSE_MS

    /** At every start and check-in while scanning is on: the work runs as its own task, never inside the caller's. */
    fun keep() {
        wanted = true
        queue(NOW)
    }

    /** Scanning is off: a download stops at its next step. What was downloaded stays. */
    fun stop() {
        wanted = false
    }

    /** Management is removed: nothing is kept. */
    fun clear() {
        stop()
        decided.clear()
        ready = emptySet()
        store.clear()
    }

    /** Every one of `needed` passed its check; one that isn't needed never holds them up. */
    fun ready(needed: Set<String>): Boolean = ready.containsAll(needed)

    /** Each model's state, for the heartbeat; empty when the app's manifest can't be read. */
    fun states(): List<ModelState> {
        val set = manifestOrNull() ?: return emptyList()

        return set.models.map { model -> decided[model] ?: pending(set, model) }
    }

    private fun pending(set: ModelManifest, model: String): ModelState {
        val files = boxFilesOf(set, model)

        if (files.all { store.has(it) }) {
            return ModelState.checking(model)
        }

        val received = files.sumOf { if (store.has(it)) it.size else store.received(it) }

        return ModelState.downloading(model, received, files.sumOf { it.size })
    }

    private fun queue(delayMs: Long) {
        if (queued) {
            return
        }

        queued = true

        later(delayMs) {
            queued = false
            step()
        }
    }

    /** One step: the checks that can run now, then one range of the next file missing. */
    private fun step() {
        if (!wanted) {
            return
        }

        val set = manifestOrNull() ?: return

        try {
            if (!checkWhatIsHere(set)) {
                refetch()
                return
            }

            val next = set.boxFiles.firstOrNull { decided[it.model]?.kind != ModelState.Kind.READY && !store.has(it) }

            if (next == null) {
                pruneOnceAllPassed(set)
                return
            }

            when (download(next)) {
                Outcome.GOT -> {
                    retryMs = FIRST_PAUSE_MS
                    queue(NOW)
                }

                Outcome.INTERRUPTED -> retry()
                Outcome.NOT_AS_PINNED -> refetch()
            }
        } catch (e: RuntimeException) {
            log("safety models: step failed", e)
            retry()
        }
    }

    /** Checks each model whose files are all here and that isn't settled yet; false when a downloaded one failed. */
    private fun checkWhatIsHere(set: ModelManifest): Boolean {
        var passed = true

        set.models
            .filter { model -> decided[model].let { it == null || it.kind == ModelState.Kind.FAILED && set.fromBox(model) } }
            .filter { model -> boxFilesOf(set, model).all { store.has(it) } }
            .forEach { model ->
                val state = check(set, model)

                decided[model] = state

                if (set.fromBox(model)) {
                    if (state.kind == ModelState.Kind.FAILED) {
                        boxFilesOf(set, model).forEach { store.delete(it) }
                        passed = false
                    } else {
                        refetchMs = FIRST_PAUSE_MS
                    }
                }
            }

        val before = ready

        ready = set.models.filter { decided[it]?.kind == ModelState.Kind.READY }.toSet()

        if (!before.containsAll(ready)) {
            readied()
        }

        return passed
    }

    /** One range of `entry`, or the whole file kept once it is all here. */
    private fun download(entry: ModelFile): Outcome {
        val range = DownloadChunks(entry.size, CHUNK_BYTES).next(store.received(entry))

        if (range == null) {
            if (store.finish(entry)) {
                return Outcome.GOT
            }

            decided[entry.model] = ModelState.failed(entry.model, ModelState.Reason.MISMATCH)
            return Outcome.NOT_AS_PINNED
        }

        return try {
            store.append(entry, fetch(entry, range))
            Outcome.GOT
        } catch (e: BoxError) {
            if (e.code == NOT_SCANNING) {
                stop()
            }

            log("safety models: the box refused ${entry.name}: ${e.code}", null)
            Outcome.INTERRUPTED
        } catch (e: IOException) {
            log("safety models: ${entry.name} interrupted", e)
            Outcome.INTERRUPTED
        }
    }

    private fun retry() {
        queue(retryMs)
        retryMs = minOf(retryMs * BACKOFF, MAX_PAUSE_MS)
    }

    private fun refetch() {
        queue(refetchMs)
        refetchMs = minOf(refetchMs * BACKOFF, MAX_PAUSE_MS)
    }

    /** The swap rule's last step: an older version goes only once every box model passed with the new one. */
    private fun pruneOnceAllPassed(set: ModelManifest) {
        if (set.models.filter { set.fromBox(it) }.all { decided[it]?.kind == ModelState.Kind.READY }) {
            store.keepOnly(set.boxFiles)
        }
    }

    private fun boxFilesOf(set: ModelManifest, model: String): List<ModelFile> =
        set.filesOf(model).filter { it.place == ModelFile.Place.BOX }

    private fun manifestOrNull(): ModelManifest? =
        try {
            read ?: manifest().also { read = it }
        } catch (e: RuntimeException) {
            log("safety models: the app's manifest can't be read", e)
            null
        } catch (e: IOException) {
            log("safety models: the app's manifest is missing", e)
            null
        }

    private companion object {
        const val NOW = 0L

        /** About a second each over the home network: check-ins go between them. */
        const val CHUNK_BYTES = 4L * 1024L * 1024L
        const val FIRST_PAUSE_MS = 60_000L
        const val MAX_PAUSE_MS = 60L * 60L * 1000L
        const val BACKOFF = 2
        const val NOT_SCANNING = "managed.safety.not_scanning"
    }
}
