package org.optigate.app.core

/** Reads a file's bytes in order, numbers big-endian; running past the end means the file isn't a plain photo. */
class ByteWalk(private val bytes: ByteArray) {

    var at: Int = 0
        private set

    val atEnd: Boolean
        get() = at == bytes.size

    fun byte(): Int {
        val value = peek()

        at += 1

        return value
    }

    fun peek(): Int {
        if (at >= bytes.size) {
            throw NotPlain(CUT_SHORT)
        }

        return bytes[at].toInt() and BYTE_MASK
    }

    fun short(): Int = byte() * BYTE_VALUES + byte()

    fun word(): Long = short().toLong() * SHORT_VALUES + short()

    fun take(count: Long): ByteArray {
        if (count < 0 || count > bytes.size - at) {
            throw NotPlain(CUT_SHORT)
        }

        val taken = bytes.copyOfRange(at, at + count.toInt())

        at += count.toInt()

        return taken
    }

    fun back(count: Int) {
        require(count in 0..at) { "back $count from $at" }

        at -= count
    }

    fun startsWith(prefix: ByteArray): Boolean =
        bytes.size - at >= prefix.size && prefix.indices.all { bytes[at + it] == prefix[it] }

    private companion object {
        const val BYTE_MASK = 255
        const val BYTE_VALUES = 256
        const val SHORT_VALUES = 65_536L
        const val CUT_SHORT = "the file is cut short"
    }
}
