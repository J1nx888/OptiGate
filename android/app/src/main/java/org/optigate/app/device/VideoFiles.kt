package org.optigate.app.device

import android.content.Context
import android.media.MediaExtractor
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.channels.FileChannel
import org.optigate.app.core.FoundItem
import org.optigate.app.core.HiddenFile
import org.optigate.app.core.MediaBytes

/**
 * Where a found video's file is (internal #534 step 4b-4c): a hidden folder's
 * file by its path, else the media index's row, among its photos when the
 * file is named like one. Read from start to end for its hash, by the
 * decoder, or a range at a time to strip it.
 */
class VideoFiles(private val context: Context, private val index: MediaIndex, private val hidden: HiddenMedia) {

    fun stream(item: FoundItem): InputStream =
        HiddenFile.pathOf(item.key)?.let { hidden.file(it).inputStream() }
            ?: index.uri(item.key)?.let { context.contentResolver.openInputStream(it) }
            ?: throw IOException(NO_FILE)

    fun source(item: FoundItem, extractor: MediaExtractor) {
        val path = HiddenFile.pathOf(item.key)

        if (path != null) {
            extractor.setDataSource(hidden.file(path).path)
            return
        }

        extractor.setDataSource(context, index.uri(item.key) ?: throw IOException(NO_FILE), null)
    }

    /** The file open for ranges; closed after. */
    fun open(item: FoundItem): VideoFile {
        val path = HiddenFile.pathOf(item.key)

        if (path != null) {
            val file = RandomAccessFile(hidden.file(path), READ)

            return VideoFile(file.channel, file)
        }

        val descriptor = context.contentResolver.openFileDescriptor(index.uri(item.key) ?: throw IOException(NO_FILE), READ)
            ?: throw IOException(NO_FILE)

        return VideoFile(FileInputStream(descriptor.fileDescriptor).channel, descriptor)
    }

    private companion object {
        const val NO_FILE = "no file for this video"
        const val READ = "r"
    }
}

/** A video file read a range at a time, never whole. */
class VideoFile(private val channel: FileChannel, private val owner: AutoCloseable) : MediaBytes, AutoCloseable {

    override val size: Long = channel.size()

    override fun read(offset: Long, length: Int): ByteArray {
        val buffer = ByteBuffer.allocate(length)

        while (buffer.hasRemaining()) {
            if (channel.read(buffer, offset + buffer.position()) < 0) {
                throw IOException(CUT_SHORT)
            }
        }

        return buffer.array()
    }

    override fun close() {
        channel.close()
        owner.close()
    }

    private companion object {
        const val CUT_SHORT = "the video ended sooner than it said"
    }
}
