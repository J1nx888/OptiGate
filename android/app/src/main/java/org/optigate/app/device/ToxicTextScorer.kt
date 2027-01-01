package org.optigate.app.device

import org.optigate.app.core.ByteLevelBpe
import org.optigate.app.core.Scores

/** granite-guardian-hap-38m: the chance a text is hate, abuse or profanity. */
class ToxicTextScorer(private val model: OnnxModel, private val tokenizer: ByteLevelBpe) {

    fun logits(ids: List<Int>): FloatArray = model.runTokens(LongArray(ids.size) { ids[it].toLong() })

    fun tokens(text: String): List<Int> = tokenizer.encodeFitting(text)

    fun toxic(text: String): Float = Scores.softmax(logits(tokens(text)))[TOXIC]

    companion object {
        const val NAME = "hap"
        const val FILE = "hap-38m-int8.onnx"

        private const val TOXIC = 1
    }
}
