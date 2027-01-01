package org.optigate.app.core

import org.json.JSONObject

/**
 * The phone filter's warning signs (internal #535 step 7, design note 11.5),
 * embedded on the PC (signs.json, from safety-models/signs.txt): general
 * descriptions of what grooming and bullying do, each in its family. A
 * text's closeness to a family is its closeness to the nearest of its signs.
 */
class WarningSigns(private val signs: List<Sign>) {

    /** One sign: its family and its unit-length embedding. */
    class Sign(val family: String, val embedding: FloatArray) {

        init {
            require(family in SafetyCategory.CONVERSATIONS) { "a sign's family is one the box judges" }
            require(embedding.isNotEmpty()) { "a sign has an embedding" }
        }
    }

    init {
        require(signs.isNotEmpty()) { "no signs" }
        require(signs.all { it.embedding.size == signs.first().embedding.size }) { "embeddings of different sizes" }
    }

    /** Each family's closeness to a unit-length text embedding. */
    fun closeness(text: FloatArray): Map<String, Float> =
        signs.groupBy { it.family }.mapValues { (_, family) -> family.maxOf { Scores.dot(it.embedding, text) } }

    companion object {
        const val FILE = "signs.json"

        fun parse(text: String): WarningSigns {
            val rows = JSONObject(text).getJSONArray("signs")

            return WarningSigns(
                (0 until rows.length()).map { index ->
                    val row = rows.getJSONObject(index)
                    val values = row.getJSONArray("embedding")

                    Sign(row.getString("family"), FloatArray(values.length()) { values.getDouble(it).toFloat() })
                },
            )
        }
    }
}
