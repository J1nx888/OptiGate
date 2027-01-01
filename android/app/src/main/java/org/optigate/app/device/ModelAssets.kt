package org.optigate.app.device

import android.content.res.AssetManager
import org.optigate.app.core.ModelManifest

/**
 * The model files inside the APK (internal #534, design note 4.9), under
 * assets/models/ with the shipped.json that pins every model file; the
 * build refuses to run without them (app/build.gradle.kts).
 */
class ModelAssets(private val assets: AssetManager) {

    fun manifest(): ModelManifest = ModelManifest.parse(text(ModelManifest.FILE))

    fun bytes(name: String): ByteArray = assets.open("$FOLDER/$name").use { it.readBytes() }

    fun text(name: String): String = bytes(name).toString(Charsets.UTF_8)

    private companion object {
        const val FOLDER = "models"
    }
}
