package org.optigate.app.spike

import android.content.Context
import java.io.File
import org.json.JSONObject
import org.optigate.app.device.DeviceStorage

/**
 * The spike's results: one JSON object per line, one file per probe, in
 * device-protected storage so jobs can log before the first unlock.
 * Read over USB with `adb exec-out run-as org.optigate.app cat ...`
 * (the internal experiment notes).
 */
class SpikeLog(private val directory: File) {

    init {
        directory.mkdirs()
    }

    @Synchronized
    fun append(file: String, line: JSONObject) {
        line.put(TIME_FIELD, System.currentTimeMillis())

        File(directory, file).appendText(line.toString() + NEWLINE)
    }

    fun file(name: String): File = File(directory, name)

    fun lines(name: String): List<JSONObject> {
        val source = file(name)

        if (!source.exists()) {
            return emptyList()
        }

        return source.readLines().filter { it.isNotBlank() }.map { JSONObject(it) }
    }

    @Synchronized
    fun clear() {
        directory.listFiles().orEmpty().forEach { it.delete() }
    }

    companion object {
        const val MEDIA = "media.jsonl"
        const val COVERAGE = "coverage.jsonl"
        const val REPORTS = "reports.jsonl"
        const val NOTIFICATIONS = "notifications.jsonl"
        const val ACCESSIBILITY = "accessibility.jsonl"
        const val SERVICES = "services.jsonl"
        const val MODELS = "models.jsonl"
        const val LEDGER = "ledger.json"

        const val TIME_FIELD = "atMs"

        private const val DIRECTORY = "spike"
        private const val NEWLINE = "\n"

        fun of(context: Context): SpikeLog =
            SpikeLog(File(DeviceStorage(context.applicationContext).context.filesDir, DIRECTORY))
    }
}
