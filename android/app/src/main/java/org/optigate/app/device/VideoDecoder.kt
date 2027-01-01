package org.optigate.app.device

import android.graphics.ImageFormat
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaExtractor
import android.media.MediaFormat
import java.io.IOException
import org.optigate.app.core.YuvMatrix

/** A video's frames in order, and what its file says about them: VideoDecoder, or a test's own. */
interface VideoFrames : AutoCloseable {

    val durationUs: Long

    val width: Int

    val height: Int

    /**
     * Each frame after `afterUs`, to `each` with whether it's the last;
     * `each` returns false to stop. True when it reached the end, false
     * when stopped. Throws IOException when the phone has no decoder free
     * now, and IllegalStateException when the video can't be decoded.
     */
    fun frames(afterUs: Long, each: (DecodedFrame, Boolean) -> Boolean): Boolean
}

/**
 * A video's picture track, decoded in order into memory (internal #534 step 4b,
 * design note 13): `MediaExtractor` reads it, `MediaCodec` decodes each
 * frame into its own buffer, and nothing is written anywhere. One frame is
 * held back until the next arrives, so the last is known to be the last.
 * Null from `open` when there's no picture track the phone can decode.
 */
class VideoDecoder private constructor(private val extractor: MediaExtractor, private val format: MediaFormat) : VideoFrames {

    private val degrees = if (format.containsKey(MediaFormat.KEY_ROTATION)) format.getInteger(MediaFormat.KEY_ROTATION) else UPRIGHT

    private val matrix =
        if (format.containsKey(MediaFormat.KEY_COLOR_STANDARD) && format.getInteger(MediaFormat.KEY_COLOR_STANDARD) != MediaFormat.COLOR_STANDARD_BT709) {
            YuvMatrix.BT601
        } else {
            YuvMatrix.BT709
        }

    private val sideways = degrees % HALF_TURN != UPRIGHT

    override val durationUs: Long = if (format.containsKey(MediaFormat.KEY_DURATION)) format.getLong(MediaFormat.KEY_DURATION) else UNKNOWN_US

    override val width: Int = format.getInteger(if (sideways) MediaFormat.KEY_HEIGHT else MediaFormat.KEY_WIDTH)

    override val height: Int = format.getInteger(if (sideways) MediaFormat.KEY_WIDTH else MediaFormat.KEY_HEIGHT)

    override fun frames(afterUs: Long, each: (DecodedFrame, Boolean) -> Boolean): Boolean {
        val name = MediaCodecList(MediaCodecList.REGULAR_CODECS).findDecoderForFormat(format) ?: throw IllegalStateException(NO_DECODER)
        val codec = MediaCodec.createByCodecName(name)

        format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible)

        try {
            codec.configure(format, null, null, 0)
            codec.start()

            if (afterUs > FIRST_US) {
                extractor.seekTo(afterUs, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
            }

            return Decoding(codec, afterUs, each).run()
        } catch (e: MediaCodec.CodecException) {
            throw if (e.errorCode in TAKEN) IOException(NONE_FREE, e) else e
        } finally {
            codec.release()
        }
    }

    override fun close() {
        extractor.release()
    }

    /** One pass through the track. */
    private inner class Decoding(private val codec: MediaCodec, private val afterUs: Long, private val each: (DecodedFrame, Boolean) -> Boolean) {

        private val info = MediaCodec.BufferInfo()

        private var inputDone = false

        /** Waits in a row for a frame once the whole track was fed: a decoder stuck on a broken file. */
        private var stalls = 0

        /** The output buffer held back, and its time. */
        private var held: Pair<Int, Long>? = null

        fun run(): Boolean {
            while (true) {
                if (!inputDone) {
                    feed()
                }

                val index = codec.dequeueOutputBuffer(info, WAIT_US)

                if (index < 0) {
                    stalled()
                    continue
                }

                stalls = 0

                val ending = info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0
                val wanted = info.size > 0 && info.presentationTimeUs > afterUs

                if (!wanted) {
                    codec.releaseOutputBuffer(index, false)

                    if (ending) {
                        return release(true)
                    }

                    continue
                }

                if (!release(false)) {
                    codec.releaseOutputBuffer(index, false)
                    return false
                }

                held = index to info.presentationTimeUs

                if (ending) {
                    return release(true)
                }
            }
        }

        private fun stalled() {
            if (inputDone && ++stalls > MAX_STALLS) {
                throw IllegalStateException(STUCK)
            }
        }

        private fun feed() {
            val index = codec.dequeueInputBuffer(WAIT_US)

            if (index < 0) {
                return
            }

            val buffer = codec.getInputBuffer(index) ?: return
            val size = extractor.readSampleData(buffer, 0)

            if (size < 0) {
                codec.queueInputBuffer(index, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                inputDone = true
            } else {
                codec.queueInputBuffer(index, 0, size, extractor.sampleTime, NO_FLAGS)
                extractor.advance()
            }
        }

        /** Hands the held frame on, `last` or not; false when `each` stopped. True with none held. */
        private fun release(last: Boolean): Boolean {
            val (index, timeUs) = held ?: return true

            held = null

            try {
                val image = codec.getOutputImage(index) ?: return true

                return image.use {
                    if (it.format != ImageFormat.YUV_420_888) throw IllegalStateException(NOT_YUV)

                    each(DecodedFrame(it, timeUs, degrees, matrix), last)
                }
            } finally {
                codec.releaseOutputBuffer(index, false)
            }
        }
    }

    companion object {
        private const val VIDEO = "video/"
        private const val UPRIGHT = 0
        private const val HALF_TURN = 180
        private const val NO_FLAGS = 0
        private const val FIRST_US = 0L
        private const val WAIT_US = 10_000L
        private const val UNKNOWN_US = 0L
        private const val NO_DECODER = "the phone has no decoder for this video"
        private const val NONE_FREE = "another app has the phone's decoders"
        private const val MAX_STALLS = 500
        private const val STUCK = "the decoder stopped giving frames"
        private const val NOT_YUV = "the decoder gave frames in a form this can't read"

        /** Android gives an app in use the decoders it needs, also one this was decoding with: that says nothing about the video. */
        private val TAKEN = setOf(MediaCodec.CodecException.ERROR_INSUFFICIENT_RESOURCE, MediaCodec.CodecException.ERROR_RECLAIMED)

        /** `source` sets the extractor's data source; null when it has no picture track the phone can decode. */
        fun open(source: (MediaExtractor) -> Unit): VideoDecoder? {
            val extractor = MediaExtractor()

            try {
                source(extractor)

                val track = (0 until extractor.trackCount).firstOrNull { extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith(VIDEO) == true }
                val format = track?.let { extractor.getTrackFormat(it) }

                if (track == null || format == null || MediaCodecList(MediaCodecList.REGULAR_CODECS).findDecoderForFormat(format) == null) {
                    extractor.release()
                    return null
                }

                extractor.selectTrack(track)

                return VideoDecoder(extractor, format)
            } catch (e: RuntimeException) {
                extractor.release()
                throw e
            }
        }
    }
}
