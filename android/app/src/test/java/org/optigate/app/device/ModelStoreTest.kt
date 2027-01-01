package org.optigate.app.device

import java.io.File
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.optigate.app.core.ModelFile
import org.optigate.app.core.Sha256

/** The downloaded models' folder (internal #534, design note 4.9), on a temporary folder. */
class ModelStoreTest {

    @get:Rule
    val storage = TemporaryFolder()

    private val content = "a model file".toByteArray()

    private val entry = ModelFile("scene.onnx", "scene", ModelFile.Place.BOX, content.size.toLong(), Sha256(content).toString())

    private val store by lazy { ModelStore(File(storage.root, "models")) }

    @Test
    fun aDownloadGrowsByRangesAndIsKeptUnderItsHash() {
        store.append(entry, content.copyOfRange(0, HALF))
        assertEquals(HALF.toLong(), store.received(entry))
        assertFalse(store.has(entry))

        store.append(entry, content.copyOfRange(HALF, content.size))

        assertTrue(store.finish(entry))
        assertTrue(store.has(entry))
        assertEquals(entry.sha256, store.file(entry).name)
        assertArrayEquals(content, store.file(entry).readBytes())
        assertEquals(0L, store.received(entry))
    }

    @Test
    fun aDownloadThatIsntThePinnedFileIsDeleted() {
        store.append(entry, "another file".toByteArray().copyOf(content.size))

        assertFalse(store.finish(entry))
        assertFalse(store.has(entry))
        assertEquals(0L, store.received(entry))
    }

    @Test
    fun aPartLongerThanTheFileStartsAgain() {
        store.append(entry, content + content)

        assertEquals(0L, store.received(entry))
    }

    @Test
    fun onlyTheKeptFilesStay() {
        store.append(entry, content)
        store.finish(entry)
        val older = File(storage.root, "models/" + "1".repeat(SHA_LENGTH)).apply { writeBytes(content) }

        store.keepOnly(listOf(entry))

        assertTrue(store.has(entry))
        assertFalse(older.exists())
    }

    private companion object {
        const val HALF = 5
        const val SHA_LENGTH = 64
    }
}
