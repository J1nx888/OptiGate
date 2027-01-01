package org.optigate.app.device

import org.optigate.app.core.ByteLevelBpe

/** granite-embedding-30m-english, the phone filter's model (internal #535 step 7): a text's unit-length embedding. */
class TextEmbedder(private val model: OnnxModel, private val tokenizer: ByteLevelBpe) {

    fun embedding(ids: List<Int>): FloatArray = model.runTokens(LongArray(ids.size) { ids[it].toLong() })

    fun tokens(text: String): List<Int> = tokenizer.encodeFitting(text)

    fun embedding(text: String): FloatArray = embedding(tokens(text))

    companion object {
        const val NAME = "signs"
        const val FILE = "signs-30m-int8.onnx"
    }
}
