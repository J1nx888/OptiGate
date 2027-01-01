package org.optigate.app.device

import ai.onnxruntime.OrtException

/**
 * A model that passed its check couldn't run on one input, out of memory
 * say. ONNX Runtime's own OrtException isn't a RuntimeException: past the
 * scanning threads' catch, it would end the app, and the tunnel with it.
 */
class ModelFailed(cause: OrtException) : RuntimeException(cause) {

    companion object {
        inline fun <T> unlessItRuns(run: () -> T): T =
            try {
                run()
            } catch (e: OrtException) {
                throw ModelFailed(e)
            }
    }
}
