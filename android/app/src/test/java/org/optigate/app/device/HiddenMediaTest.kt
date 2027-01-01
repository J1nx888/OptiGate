package org.optigate.app.device

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** The hidden folders' walk (internal #534, the internal design notes 4.2 #5), on a temporary folder. */
class HiddenMediaTest {

    @get:Rule
    val storage = TemporaryFolder()

    private fun file(path: String, bytes: Int = PHOTO_BYTES): File =
        File(storage.root, path).apply {
            parentFile?.mkdirs()
            writeBytes(ByteArray(bytes))
        }

    private fun found(): List<String> {
        val media = HiddenMedia(storage.root)

        return media.files(media.folders()).map { it.path }.sorted()
    }

    @Test
    fun aNoMediaFolderAndWhatIsUnderItAreHidden() {
        file("Chat/Media/.nomedia", bytes = 0)
        file("Chat/Media/a.jpg")
        file("Chat/Media/Sent/b.mp4")

        assertEquals(listOf("Chat/Media/Sent/b.mp4", "Chat/Media/a.jpg"), found())
    }

    @Test
    fun aFolderNamedWithADotIsHidden() {
        file("Chat/.Statuses/a.jpg")

        assertEquals(listOf("Chat/.Statuses/a.jpg"), found())
    }

    @Test
    fun theIndexedFoldersAreLeftToTheIndex() {
        file("DCIM/Camera/a.jpg")

        assertTrue(found().isEmpty())
    }

    @Test
    fun onlyPhotosAndVideosAreListed() {
        file("Secret/.nomedia", bytes = 0)
        file("Secret/notes.txt")
        file("Secret/chat.db")
        file("Secret/a.PNG")

        assertEquals(listOf("Secret/a.PNG"), found())
    }

    @Test
    fun otherAppsPrivateFoldersAreNotWalked() {
        file("Android/data/com.example/.nomedia", bytes = 0)
        file("Android/data/com.example/a.jpg")

        assertTrue(found().isEmpty())
    }

    @Test
    fun aFileIsKnownByItsSizeAndLastChange() {
        val photo = file("Secret/.hidden/a.jpg")

        val listed = HiddenMedia(storage.root).let { it.files(it.folders()) }.single()

        assertEquals(photo.length(), listed.sizeBytes)
        assertEquals(photo.lastModified(), listed.modifiedMs)
        assertEquals("image/jpeg", listed.mimeType)
    }

    private companion object {
        const val PHOTO_BYTES = 1_024
    }
}
