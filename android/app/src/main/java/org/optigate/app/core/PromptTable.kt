package org.optigate.app.core

import org.json.JSONObject

/**
 * SigLIP's fixed prompts, embedded on the PC (siglip-prompts.json), and how
 * an image embedding is scored against them: SigLIP's own sigmoid scores are
 * too strict to threshold, so each prompt gets its share of a softmax over
 * all of them, and a category the sum of its prompts' shares.
 */
class PromptTable(
    val categories: List<String>,
    private val embeddings: List<FloatArray>,
    private val scale: Float,
    private val bias: Float,
) {

    init {
        require(categories.size == embeddings.size && categories.isNotEmpty()) { "one category per prompt" }
        require(embeddings.all { it.size == embeddings.first().size }) { "embeddings of different sizes" }
    }

    /** Each category's share, for a unit-length image embedding. */
    fun shares(image: FloatArray): Map<String, Float> {
        require(image.size == embeddings.first().size) { "embedding size ${image.size}" }

        val logits = FloatArray(embeddings.size) { prompt -> scale * Scores.dot(embeddings[prompt], image) + bias }

        val prompts = Scores.softmax(logits)

        return categories.indices.groupBy({ categories[it] }, { prompts[it] }).mapValues { (_, shares) -> shares.sum() }
    }

    companion object {
        const val FILE = "siglip-prompts.json"

        fun parse(text: String): PromptTable {
            val json = JSONObject(text)

            val categories = json.getJSONArray("categories")

            val rows = json.getJSONArray("embeddings")

            return PromptTable(
                categories = (0 until categories.length()).map { categories.getString(it) },
                embeddings = (0 until rows.length()).map { row ->
                    val values = rows.getJSONArray(row)

                    FloatArray(values.length()) { values.getDouble(it).toFloat() }
                },
                scale = json.getDouble("logitScale").toFloat(),
                bias = json.getDouble("logitBias").toFloat(),
            )
        }
    }
}
