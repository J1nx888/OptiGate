package org.optigate.app.core

import kotlin.math.exp

/** Softmax over a model's logits, and how close two embeddings are. */
object Scores {

    /** The dot product: for unit-length embeddings, their cosine. */
    fun dot(a: FloatArray, b: FloatArray): Float {
        require(a.size == b.size) { "embeddings of sizes ${a.size} and ${b.size}" }

        return a.indices.sumOf { (a[it] * b[it]).toDouble() }.toFloat()
    }

    fun softmax(logits: FloatArray): FloatArray {
        val highest = logits.maxOrNull() ?: return logits

        val shifted = logits.map { exp((it - highest).toDouble()) }

        val total = shifted.sum()

        return FloatArray(logits.size) { (shifted[it] / total).toFloat() }
    }

    fun largestDifference(expected: List<Double>, actual: FloatArray): Double {
        require(expected.size == actual.size) { "${expected.size} expected values, ${actual.size} actual" }

        return expected.indices.maxOfOrNull { kotlin.math.abs(expected[it] - actual[it]) } ?: 0.0
    }
}
