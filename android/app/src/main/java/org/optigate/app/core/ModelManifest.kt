package org.optigate.app.core

import org.json.JSONObject

/**
 * The model files this app was built with (shipped.json, inside the APK
 * with them): which models there are, and each one's files. A model is the
 * files sharing its name, one of them ONNX; it comes from the box when any
 * of them does.
 */
class ModelManifest(private val files: List<ModelFile>) {

    init {
        require(files.map { it.name }.toSet().size == files.size) { "a file is listed twice" }
        require(files.filter { it.isModel }.map { it.model }.let { it.toSet().size == it.size }) { "a model has two ONNX files" }
    }

    /** Each model, in shipped.json's order. */
    val models: List<String> = files.filter { it.isModel }.map { it.model }

    fun filesOf(model: String): List<ModelFile> = files.filter { it.model == model }

    fun onnxOf(model: String): ModelFile = files.single { it.model == model && it.isModel }

    fun file(name: String): ModelFile = files.single { it.name == name }

    fun fromBox(model: String): Boolean = filesOf(model).any { it.place == ModelFile.Place.BOX }

    /** Every file the box sends. */
    val boxFiles: List<ModelFile> = files.filter { it.place == ModelFile.Place.BOX }

    companion object {
        const val FILE = "shipped.json"

        fun parse(text: String): ModelManifest {
            val list = JSONObject(text).getJSONArray("files")

            return ModelManifest((0 until list.length()).map { ModelFile.from(list.getJSONObject(it)) })
        }
    }
}
