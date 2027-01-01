package org.optigate.app.device

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.os.SystemClock
import java.io.File
import java.nio.FloatBuffer
import java.nio.LongBuffer

/**
 * One ONNX model loaded with ONNX Runtime (MIT, design note section 6),
 * from a file or, for a model inside the app, its bytes, with how long
 * loading took. Every model safety scanning runs has one output.
 */
class OnnxModel private constructor(
    threads: Int,
    open: (OrtEnvironment, OrtSession.SessionOptions) -> OrtSession,
) : AutoCloseable {

    constructor(file: File, threads: Int) : this(threads, { environment, options ->
        environment.createSession(file.absolutePath, options)
    })

    constructor(bytes: ByteArray, threads: Int) : this(threads, { environment, options ->
        environment.createSession(bytes, options)
    })

    private val environment = OrtEnvironment.getEnvironment()

    private val session: OrtSession

    val loadMs: Long

    init {
        require(threads >= 0) { "negative thread count" }

        val started = SystemClock.elapsedRealtime()

        val options = OrtSession.SessionOptions().apply {
            if (threads > 0) {
                setIntraOpNumThreads(threads)
            }
        }

        session = open(environment, options)

        loadMs = SystemClock.elapsedRealtime() - started
    }

    /** One float input; answers the output's values in order. Throws ModelFailed when it can't run. */
    fun run(input: String, values: FloatArray, shape: LongArray): FloatArray = ModelFailed.unlessItRuns {
        OnnxTensor.createTensor(environment, FloatBuffer.wrap(values), shape).use { tensor ->
            output(mapOf(input to tensor))
        }
    }

    /** Token ids and their attention mask (all ones), for the text model. Throws ModelFailed when it can't run. */
    fun runTokens(ids: LongArray): FloatArray = ModelFailed.unlessItRuns {
        val shape = longArrayOf(BATCH, ids.size.toLong())

        val mask = LongArray(ids.size) { ATTEND }

        OnnxTensor.createTensor(environment, LongBuffer.wrap(ids), shape).use { tokens ->
            OnnxTensor.createTensor(environment, LongBuffer.wrap(mask), shape).use { attention ->
                output(mapOf(INPUT_IDS to tokens, ATTENTION_MASK to attention))
            }
        }
    }

    /** The output's shape from the last run, e.g. the text model's steps and classes. */
    var lastShape: LongArray = LongArray(0)
        private set

    private fun output(inputs: Map<String, OnnxTensor>): FloatArray =
        session.run(inputs).use { result ->
            val tensor = result.get(0) as OnnxTensor

            lastShape = tensor.info.shape

            val buffer = tensor.floatBuffer

            FloatArray(buffer.remaining()).also { buffer.get(it) }
        }

    override fun close() {
        session.close()
    }

    companion object {
        const val BATCH = 1L

        private const val ATTEND = 1L
        private const val INPUT_IDS = "input_ids"
        private const val ATTENTION_MASK = "attention_mask"
    }
}
