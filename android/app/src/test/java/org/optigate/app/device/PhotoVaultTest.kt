package org.optigate.app.device

import java.io.File
import java.security.ProviderException
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.optigate.app.core.PhotoOrientation
import org.optigate.app.core.PlainPhoto
import org.optigate.app.core.QueuedPhoto

/** The sealed photos on the phone (internal #534, design note 4.7). */
class PhotoVaultTest {

    @get:Rule
    val temporary = TemporaryFolder()

    private val folder by lazy { File(temporary.root, "safety-queue") }

    private var key: SecretKey? = null

    private fun freshKey(): SecretKey = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()

    private val vault by lazy { PhotoVault(folder, { key ?: freshKey().also { key = it } }, { key = null }) }

    private val marker = "OPTIGATE-CANARY".toByteArray()

    private val bytes = ByteArray(QueuedPhoto.PART_BYTES + 100) { marker[it % marker.size] }

    private fun photo(id: String = "a-1") = QueuedPhoto.of(id, PlainPhoto(bytes, PhotoOrientation.UPRIGHT), nowMs = 1)

    private fun files(): List<File> = folder.walk().filter { it.isFile }.toList()

    @Test
    fun itOpensToTheSameBytes() {
        assertTrue(vault.seal(photo(), bytes))

        assertArrayEquals(bytes, vault.part(photo(), 0)!! + vault.part(photo(), 1)!!)
        assertEquals(setOf("a-1"), vault.ids())
    }

    @Test
    fun nothingOfItIsReadableOnDisk() {
        vault.seal(photo(), bytes)

        assertEquals(3, files().size)
        files().forEach { assertFalse(it.name, "CANARY" in String(it.readBytes(), Charsets.ISO_8859_1)) }
    }

    @Test
    fun eachPhotoHasItsOwnKey() {
        vault.seal(photo("a"), bytes)
        vault.seal(photo("b"), bytes)

        File(folder, "a/key").copyTo(File(folder, "b/key"), overwrite = true)

        assertNull(vault.part(photo("b"), 0))
    }

    @Test
    fun aPartOpensOnlyInItsPlace() {
        vault.seal(photo(), bytes)

        File(folder, "a-1/1").copyTo(File(folder, "a-1/0"), overwrite = true)

        assertNull(vault.part(photo(), 0))
    }

    @Test
    fun aChangedPartDoesntOpen() {
        vault.seal(photo(), bytes)

        val part = File(folder, "a-1/0")
        part.writeBytes(part.readBytes().also { it[it.size - 1] = (it[it.size - 1] + 1).toByte() })

        assertNull(vault.part(photo(), 0))

        part.writeBytes(ByteArray(3))
        assertNull(vault.part(photo(), 0))
    }

    @Test
    fun destroyingRemovesTheKeyAndEveryPart() {
        vault.seal(photo("a"), bytes)
        vault.seal(photo("b"), bytes)

        vault.destroy("a")

        assertEquals(setOf("b"), vault.ids())
        assertNull(vault.part(photo("a"), 0))
        assertEquals(3, files().size)
    }

    @Test
    fun clearingMakesEvenACopyUnreadable() {
        vault.seal(photo(), bytes)

        val copy = File(temporary.root, "copy")
        folder.copyRecursively(copy)
        vault.clear()
        assertFalse(folder.exists())
        copy.copyRecursively(folder)

        assertNull(vault.part(photo(), 0))
    }

    @Test
    fun oneThatCantBeSealedLeavesNothing() {
        val broken = PhotoVault(folder, { throw ProviderException("no Keystore") }, {})

        assertFalse(broken.seal(photo(), bytes))
        assertEquals(emptySet<String>(), broken.ids())
    }

    @Test
    fun aKeystoreThatFailsForNowIsNotAPhotoThatCantBeOpened() {
        vault.seal(photo(), bytes)

        val busy = PhotoVault(folder, { throw ProviderException("busy") }, {})

        assertThrows(ProviderException::class.java) { busy.part(photo(), 0) }
    }

    @Test
    fun anEmptyVaultHoldsNothing() {
        assertEquals(emptySet<String>(), vault.ids())
        assertNull(vault.part(photo(), 0))
    }
}
