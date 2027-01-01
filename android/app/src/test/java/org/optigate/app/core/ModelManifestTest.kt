package org.optigate.app.core

import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The app's pinned model files (internal #534, design note 4.9, safety-models/shipped.json), and the ranges a download asks for. */
class ModelManifestTest {

    private fun entry(file: String, model: String, where: String, content: ByteArray = file.toByteArray()): JSONObject =
        JSONObject()
            .put("file", file)
            .put("model", model)
            .put("where", where)
            .put("bytes", content.size)
            .put("sha256", Sha256(content).toString())

    private fun manifest(vararg entries: JSONObject): ModelManifest =
        ModelManifest.parse(JSONObject().put("release", "models-1").put("files", JSONArray(entries.toList())).toString())

    @Test
    fun aModelIsItsFilesAndComesFromTheBoxWhenAnyDoes() {
        val manifest = manifest(
            entry("marqo.onnx", "marqo", "apk"),
            entry("marqo-labels.json", "marqo", "apk"),
            entry("golden.json", "golden", "apk"),
            entry("siglip.onnx", "siglip", "box"),
            entry("siglip-prompts.json", "siglip", "box"),
        )

        assertEquals(listOf("marqo", "siglip"), manifest.models)
        assertEquals(listOf("marqo.onnx", "marqo-labels.json"), manifest.filesOf("marqo").map { it.name })
        assertEquals("siglip.onnx", manifest.onnxOf("siglip").name)
        assertFalse(manifest.fromBox("marqo"))
        assertTrue(manifest.fromBox("siglip"))
        assertEquals(listOf("siglip.onnx", "siglip-prompts.json"), manifest.boxFiles.map { it.name })
    }

    @Test
    fun aFileMatchesOnlyAsPinned() {
        val content = "model bytes".toByteArray()
        val file = ModelFile.from(entry("m.onnx", "m", "apk", content))

        assertTrue(file.matches(content))
        assertFalse(file.matches("other bytes".toByteArray()))
        assertFalse(file.matches(content + content))
    }

    @Test
    fun aManifestThatIsntWholeIsRefused() {
        assertThrows(IllegalArgumentException::class.java) { manifest(entry("a.onnx", "a", "apk"), entry("a.onnx", "a", "apk")) }
        assertThrows(IllegalArgumentException::class.java) { manifest(entry("a.onnx", "a", "apk"), entry("b.onnx", "a", "apk")) }
        assertThrows(IllegalArgumentException::class.java) { manifest(entry("a.onnx", "a", "phone")) }
        assertThrows(IllegalArgumentException::class.java) { manifest(entry("a.onnx", "a", "apk").put("sha256", "abc")) }
        assertThrows(IllegalArgumentException::class.java) { manifest(entry("a.onnx", "a", "apk").put("bytes", 0)) }
    }

    @Test
    fun theRepositorysShippedJsonIsThePictureModelsTheWordModelsAndTheFilter() {
        val manifest = ModelManifest.parse(File(SHIPPED).readText())

        assertEquals(listOf("marqo", "nudenet", "ocr-tiny-det", "ocr-tiny-rec", "siglip", "hap", "signs"), manifest.models)
        assertEquals(listOf("siglip", "hap", "signs"), manifest.models.filter { manifest.fromBox(it) })
        assertEquals(ModelFile.Place.APP, manifest.file(Golden.FILE).place)
        assertEquals(ModelFile.Place.APP, manifest.file("ocr-tiny-rec-dict.txt").place)
        assertEquals(ModelFile.Place.BOX, manifest.file(PromptTable.FILE).place)
        assertEquals(ModelFile.Place.BOX, manifest.file(ByteLevelBpe.vocabularyFile("hap")).place)
        assertEquals(ModelFile.Place.BOX, manifest.file(ByteLevelBpe.mergesFile("hap")).place)
        assertEquals(ModelFile.Place.BOX, manifest.file(WarningSigns.FILE).place)
        assertEquals(ModelFile.Place.BOX, manifest.file(ByteLevelBpe.vocabularyFile("signs")).place)
    }

    @Test
    fun aDownloadAsksForEachRangeInTurnAndResumes() {
        val chunks = DownloadChunks(size = 10, chunkBytes = 4)

        assertEquals(0L..3L, chunks.next(0))
        assertEquals(4L..7L, chunks.next(4))
        assertEquals(8L..9L, chunks.next(8))
        assertEquals(5L..8L, chunks.next(5))
        assertNull(chunks.next(10))
        assertThrows(IllegalArgumentException::class.java) { chunks.next(11) }
    }

    @Test
    fun aFilesHashIsItsBytesHash() {
        val file = File.createTempFile("sha", ".bin").apply { deleteOnExit() }
        val bytes = ByteArray(BIG) { (it % BYTE_VALUES).toByte() }
        file.writeBytes(bytes)

        assertEquals(Sha256(bytes).toString(), Sha256.of(file).toString())
    }

    private companion object {
        /** Unit tests run in android/app. */
        const val SHIPPED = "../../safety-models/shipped.json"

        /** Over the one-megabyte chunk it reads in. */
        const val BIG = 3 * 1024 * 1024 + 7
        const val BYTE_VALUES = 251
    }
}
