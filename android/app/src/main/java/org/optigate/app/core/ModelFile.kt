package org.optigate.app.core

import org.json.JSONObject

/**
 * One of safety scanning's model files as the app pins it (internal #534, design
 * note 4.9, safety-models/shipped.json): the model it belongs to, whether it
 * ships inside the app or comes from the box, and its size and SHA-256.
 * Only a file that matches both is ever used.
 */
class ModelFile(val name: String, val model: String, val place: Place, val size: Long, val sha256: String) {

    init {
        require(name.isNotBlank() && model.isNotBlank()) { "a model file has a name and a model" }
        require(size > 0) { "$name is empty" }
        require(SHA256.matches(sha256)) { "$name's SHA-256 isn't one" }
    }

    enum class Place(val key: String) {
        APP("apk"),
        BOX("box"),
    }

    /** The model itself, as opposed to its labels, prompts or test values. */
    val isModel: Boolean = name.endsWith(ONNX)

    fun matches(bytes: ByteArray): Boolean = bytes.size.toLong() == size && Sha256(bytes).toString() == sha256

    companion object {
        private const val ONNX = ".onnx"
        private val SHA256 = Regex("[0-9a-f]{64}")

        fun from(json: JSONObject): ModelFile {
            val where = json.getString("where")

            return ModelFile(
                name = json.getString("file"),
                model = json.getString("model"),
                place = Place.entries.firstOrNull { it.key == where } ?: throw IllegalArgumentException("unknown place $where"),
                size = json.getLong("bytes"),
                sha256 = json.getString("sha256"),
            )
        }
    }
}
