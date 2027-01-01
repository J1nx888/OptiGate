package org.optigate.app.device

import java.io.File
import java.io.IOException
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.optigate.app.core.BoxError
import org.optigate.app.core.ModelFile
import org.optigate.app.core.ModelManifest
import org.optigate.app.core.ModelState
import org.optigate.app.core.Sha256

/**
 * Safety scanning's models on the phone (internal #534, design note 4.9, "Tested"):
 * a missing model, a corrupt file, an interrupted download and an older
 * version, with the box, the self-check and the work thread stood in for.
 */
class SafetyModelsTest {

    @get:Rule
    val storage = TemporaryFolder()

    /** Over one range, so it takes two. */
    private val scene = ByteArray(FIVE_MEGABYTES) { (it % BYTE_VALUES).toByte() }

    private val prompts = "prompts".toByteArray()

    private val manifest = ModelManifest.parse(
        JSONObject().put("files", JSONArray(listOf(
            entry("nudity.onnx", "nudity", "apk", "app model".toByteArray()),
            entry("scene.onnx", "scene", "box", scene),
            entry("scene-prompts.json", "scene", "box", prompts),
        ))).toString(),
    )

    private val store by lazy { ModelStore(File(storage.root, "models")) }

    /** What the box sends for each file; a file missing here is refused. */
    private val served = mutableMapOf("scene.onnx" to scene, "scene-prompts.json" to prompts)

    /** Ranges asked for, by file. */
    private val asked = mutableListOf<Pair<String, LongRange>>()

    /** The next requests that fail, in order. */
    private val failures = ArrayDeque<Exception>()

    /** What the self-check answers for each model; ready unless set. */
    private val checks = mutableMapOf<String, ModelState.Reason>()

    private val checked = mutableListOf<String>()

    /** The work thread: each task with its delay, run in turn. */
    private val queue = ArrayDeque<Pair<Long, () -> Unit>>()

    private val delays = mutableListOf<Long>()

    private var readied = 0

    private val models by lazy {
        SafetyModels(
            { manifest },
            { _, model ->
                checked.add(model)
                checks[model]?.let { ModelState.failed(model, it) } ?: ModelState.ready(model)
            },
            store,
            { entry, range ->
                asked.add(entry.name to range)
                failures.removeFirstOrNull()?.let { throw it }
                val bytes = served[entry.name] ?: throw BoxError(NOT_FOUND, "managed.safety.no_model", "")
                bytes.copyOfRange(range.first.toInt(), range.last.toInt() + 1)
            },
            { delayMs, task -> queue.addLast(delayMs to task) },
            { _, _ -> },
            { readied++ },
        )
    }

    private fun entry(file: String, model: String, where: String, content: ByteArray): JSONObject =
        JSONObject()
            .put("file", file)
            .put("model", model)
            .put("where", where)
            .put("bytes", content.size)
            .put("sha256", Sha256(content).toString())

    /** Runs the queued work, as the work thread would, until nothing waits. */
    private fun work(limit: Int = MAX_STEPS) {
        repeat(limit) {
            val (delayMs, task) = queue.removeFirstOrNull() ?: return
            delays.add(delayMs)
            task()
        }
    }

    private fun state(model: String): ModelState = models.states().single { it.model == model }

    private fun file(name: String): ModelFile = manifest.file(name)

    @Test
    fun beforeAnythingRunsTheAppModelIsCheckingAndTheBoxModelDownloading() {
        val states = models.states().associate { it.model to it.toJson() }

        assertEquals("checking", states.getValue("nudity").getString("state"))
        assertEquals("downloading", states.getValue("scene").getString("state"))
        assertEquals(0L, states.getValue("scene").getLong("received"))
        assertEquals((scene.size + prompts.size).toLong(), states.getValue("scene").getLong("size"))
    }

    @Test
    fun eachModelThatBecomesReadyIsTold() {
        models.keep()
        work()
        assertEquals("the app's own, then the box's", 2, readied)

        models.keep()
        work()
        assertEquals(2, readied)
    }

    @Test
    fun theBoxModelIsDownloadedInRangesThenCheckedLikeTheAppModel() {
        models.keep()
        work()

        assertEquals(ModelState.Kind.READY, state("nudity").kind)
        assertEquals(ModelState.Kind.READY, state("scene").kind)
        assertEquals(
            listOf(
                "scene.onnx" to (0L until CHUNK),
                "scene.onnx" to (CHUNK until scene.size.toLong()),
                "scene-prompts.json" to (0L until prompts.size.toLong()),
            ),
            asked,
        )
        assertArrayEquals(scene, store.file(file("scene.onnx")).readBytes())
        assertEquals(listOf("nudity", "scene"), checked)
    }

    @Test
    fun anInterruptedDownloadResumesWhereItStoppedAfterAPause() {
        failures.addLast(IOException("the tunnel dropped"))

        models.keep()
        work(limit = 1)

        assertEquals(ModelState.Kind.DOWNLOADING, state("scene").kind)
        assertEquals(MINUTE, queue.single().first)

        work()

        assertEquals(ModelState.Kind.READY, state("scene").kind)
        assertEquals(listOf(0L until CHUNK, 0L until CHUNK, CHUNK until scene.size.toLong()), asked.filter { it.first == "scene.onnx" }.map { it.second })
    }

    @Test
    fun eachFailureWaitsLongerUpToAnHour() {
        repeat(FAILURES) { failures.addLast(IOException("offline")) }

        models.keep()
        work(limit = FAILURES + 1)

        val pauses = delays.drop(1)
        assertEquals(listOf(MINUTE, 2 * MINUTE, 4 * MINUTE, 8 * MINUTE, 16 * MINUTE, 32 * MINUTE, HOUR, HOUR), pauses.take(FAILURES))
    }

    @Test
    fun aCorruptDownloadIsRefusedDeletedAndDownloadedAgain() {
        served["scene-prompts.json"] = "tampered".toByteArray().copyOf(prompts.size)

        models.keep()
        work(limit = 5)

        assertEquals(MINUTE, queue.single().first)
        assertEquals(ModelState.Kind.FAILED, state("scene").kind)
        assertEquals(ModelState.Reason.MISMATCH, state("scene").reason)
        assertFalse(store.has(file("scene-prompts.json")))
        assertEquals(0L, store.received(file("scene-prompts.json")))

        served["scene-prompts.json"] = prompts
        work()

        assertEquals(ModelState.Kind.READY, state("scene").kind)
    }

    @Test
    fun aDownloadedModelThatFailsItsSelfCheckIsDeletedAndDownloadedAgain() {
        checks["scene"] = ModelState.Reason.SELF_CHECK

        models.keep()
        work(limit = 6)

        assertEquals(ModelState.Reason.SELF_CHECK, state("scene").reason)
        assertFalse(store.has(file("scene.onnx")))
        assertEquals(MINUTE, queue.single().first)

        checks.remove("scene")
        work()

        assertEquals(ModelState.Kind.READY, state("scene").kind)
        assertEquals(listOf("nudity", "scene", "scene"), checked)
    }

    @Test
    fun aModelThatKeepsFailingIsDownloadedLessAndLessOften() {
        checks["scene"] = ModelState.Reason.SELF_CHECK

        models.keep()
        work()

        assertEquals(listOf(MINUTE, 2 * MINUTE, 4 * MINUTE, 8 * MINUTE), delays.filter { it > 0 }.take(4))
    }

    @Test
    fun aFailedAppModelStaysFailedUntilTheAppIsUpdated() {
        checks["nudity"] = ModelState.Reason.UNLOADABLE

        models.keep()
        work()
        models.keep()
        work()

        assertEquals(ModelState.Reason.UNLOADABLE, state("nudity").reason)
        assertEquals(1, checked.count { it == "nudity" })
    }

    @Test
    fun anOlderVersionStaysUntilTheNewOnePassed() {
        val older = File(storage.root, "models/" + "0".repeat(SHA_LENGTH)).apply {
            parentFile?.mkdirs()
            writeBytes(ByteArray(1))
        }
        failures.addLast(IOException("offline"))

        models.keep()
        work(limit = 2)

        assertTrue(older.exists())

        work()

        assertFalse(older.exists())
        assertTrue(store.has(file("scene.onnx")))
    }

    @Test
    fun theBoxSayingScanningIsOffStopsTheDownload() {
        failures.addLast(BoxError(FORBIDDEN, "managed.safety.not_scanning", ""))

        models.keep()
        work()

        assertEquals(1, asked.size)
        assertTrue(queue.isEmpty())
    }

    @Test
    fun turnedOffTheDownloadStopsAtItsNextStep() {
        models.keep()
        work(limit = 1)
        models.stop()
        work()

        assertEquals(1, asked.size)
    }

    @Test
    fun readyIsOnlyOfTheModelsNeeded() {
        checks["scene"] = ModelState.Reason.SELF_CHECK

        assertFalse(models.ready(setOf("nudity")))

        models.keep()
        work(limit = 6)

        assertTrue(models.ready(setOf("nudity")))
        assertFalse(models.ready(setOf("nudity", "scene")))
        assertFalse(models.ready(setOf("nudity", "unknown")))

        checks.remove("scene")
        work()

        assertTrue(models.ready(setOf("nudity", "scene")))

        models.clear()

        assertFalse(models.ready(setOf("nudity")))
    }

    @Test
    fun aModelTheBoxDoesntHaveNeverHoldsUpTheOthers() {
        served.clear()

        models.keep()
        work(limit = 3)

        assertTrue(models.ready(setOf("nudity")))
        assertEquals(ModelState.Kind.DOWNLOADING, state("scene").kind)
    }

    @Test
    fun removedNothingIsKept() {
        models.keep()
        work()

        models.clear()

        assertFalse(store.has(file("scene.onnx")))
        assertEquals(ModelState.Kind.CHECKING, state("nudity").kind)
    }

    private companion object {
        const val FIVE_MEGABYTES = 5 * 1024 * 1024
        const val CHUNK = 4L * 1024L * 1024L
        const val BYTE_VALUES = 251
        const val NOT_FOUND = 404
        const val FORBIDDEN = 403
        const val SHA_LENGTH = 64
        const val MAX_STEPS = 100
        const val FAILURES = 8
        const val MINUTE = 60_000L
        const val HOUR = 60L * MINUTE
    }
}
