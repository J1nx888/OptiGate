package org.optigate.app.spike

import android.app.Activity
import android.graphics.Typeface
import android.os.Bundle
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import org.optigate.app.spike.models.ModelBench
import org.optigate.app.spike.models.ModelFiles
import org.optigate.app.spike.models.ModelSelfCheck

/**
 * The spike's one screen, in debug builds only (internal #534, design note
 * section 12). Opened over USB:
 * `adb shell am start -n org.optigate.app/.spike.SpikeActivity`.
 * Each button runs one probe off the main thread and shows its result;
 * everything is also written to the spike's log files.
 */
class SpikeActivity : Activity() {

    private lateinit var output: TextView

    private lateinit var log: SpikeLog

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Long runs (the model bench) driven over adb: the phone mustn't lock mid-session.
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        log = SpikeLog.of(this)

        output = TextView(this).apply {
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }

        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(PADDING, PADDING, PADDING, PADDING)
        }

        actions().forEach { (label, action) -> column.addView(button(label, action)) }
        column.addView(output)

        setContentView(ScrollView(this).apply { addView(column) })
    }

    private fun actions(): List<Pair<String, () -> String>> =
        listOf(
            "Capability report" to ::capabilities,
            "Grant scanning permissions" to { report(SpikeGrants(this).grant()) },
            "Deny scanning permissions" to { report(SpikeGrants(this).deny()) },
            "Release permissions to the user" to { report(SpikeGrants(this).release()) },
            "Coverage: list media" to { CoverageReport(MediaCatalog(this), log).run() },
            "Hidden (.nomedia) folders" to ::hiddenFolders,
            "Start watching new media" to ::startWatching,
            "Stop watching" to ::stopWatching,
            "Latency summary" to { LatencyReport(log).summary() },
            "Restore listener and accessibility" to ::restoreServices,
            "SMS and MMS counts" to { SmsProbe(contentResolver).counts().toString(INDENT) },
            "Models: self-check" to { models { ModelSelfCheck(it, log).run().toString(INDENT) } },
            "Models: time on photos (2 threads)" to { models { ModelBench(this, it, log, BACKGROUND_THREADS).run().toString(INDENT) } },
            "Models: time on photos (all cores)" to { models { ModelBench(this, it, log, ALL_CORES).run().toString(INDENT) } },
            "Models: false alarms (Pictures/OptiGateFloor)" to {
                models { ModelBench(this, it, log, BACKGROUND_THREADS).falseAlarms(FLOOR_FOLDER).toString(INDENT) }
            },
            "Clear the spike's logs" to ::clearLogs,
        )

    private fun button(label: String, action: () -> String): Button =
        Button(this).apply {
            text = label
            setOnClickListener { run(label, action) }
        }

    private fun run(label: String, action: () -> String) {
        output.text = "$label..."

        Thread {
            val result = try {
                action()
            } catch (failure: RuntimeException) {
                "failed: $failure"
            }

            runOnUiThread { output.text = "$label\n\n$result" }
        }.start()
    }

    private fun capabilities(): String {
        val report = CapabilityReport(this).collect()

        log.append(SpikeLog.REPORTS, JSONObject().put("capabilities", report))

        return report.toString(INDENT)
    }

    private fun hiddenFolders(): String {
        val folders = HiddenFolders()

        if (!folders.allowed()) {
            return "no all-files access (grant it over adb: the internal experiment notes)"
        }

        val found = folders.find()

        log.append(SpikeLog.REPORTS, JSONObject().put("hiddenFolders", JSONArray(found)))

        return JSONArray(found).toString(INDENT)
    }

    private fun startWatching(): String {
        MediaWatch(applicationContext).start()

        return "watching: observer, content trigger and 15-minute sweep. Take photos, then Latency summary."
    }

    private fun stopWatching(): String {
        MediaWatch(applicationContext).stop()

        return "stopped"
    }

    private fun restoreServices(): String {
        val keeper = ServiceKeeper(applicationContext, log)

        keeper.restore(MediaWatch.BUTTON)

        return if (keeper.allowed()) "checked: see services.jsonl" else "no WRITE_SECURE_SETTINGS (grant it over adb)"
    }

    /** The models pushed over adb (the internal experiment notes, section 6), or why there are none. */
    private fun models(action: (ModelFiles) -> String): String {
        val files = ModelFiles.of(this)

        return if (files.present()) action(files) else "no models: push them first (the internal experiment notes, section 6)"
    }

    private fun clearLogs(): String {
        MediaWatch(applicationContext).stop()
        log.clear()

        return "cleared (watching stopped; the next start takes a new baseline)"
    }

    private fun report(results: Map<String, Boolean>): String {
        val json = JSONObject()

        results.forEach { (permission, accepted) -> json.put(permission, accepted) }

        log.append(SpikeLog.REPORTS, JSONObject().put("grants", json))

        return json.toString(INDENT) + "\n\nNow run Capability report and look at Settings > Apps > OptiGate > Permissions."
    }

    private companion object {
        const val PADDING = 32
        const val INDENT = 2
        /** What a background scanner might be allowed; 0 lets ONNX Runtime use every core. */
        const val BACKGROUND_THREADS = 2
        const val ALL_CORES = 0

        /** The benign photos the floor's false-alarm run reads (the internal experiment notes). */
        const val FLOOR_FOLDER = "Pictures/OptiGateFloor/"
    }
}
