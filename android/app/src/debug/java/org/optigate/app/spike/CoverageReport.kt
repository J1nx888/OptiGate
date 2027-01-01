package org.optigate.app.spike

import org.json.JSONObject

/**
 * Where the phone's media lives (design note 12.2 #3): every indexed item
 * goes to the coverage log, and the screen gets counts per collection and
 * folder, plus trashed, pending and the apps that saved them.
 */
class CoverageReport(private val catalog: MediaCatalog, private val log: SpikeLog) {

    fun run(): String {
        val items = catalog.all()

        items.forEach { log.append(SpikeLog.COVERAGE, line(it)) }

        val folders = items.groupingBy { "${it.collection} ${it.relativePath}" }.eachCount()

        val owners = items.map { it.ownerPackage.ifEmpty { UNKNOWN_OWNER } }.toSet()

        return buildString {
            appendLine("items: ${items.size}, trashed: ${items.count { it.trashed }}, pending: ${items.count { it.pending }}")
            folders.entries.sortedByDescending { it.value }.forEach { appendLine("  ${it.value}  ${it.key}") }
            appendLine("saved by: ${owners.sorted().joinToString()}")
        }
    }

    private fun line(item: MediaItem): JSONObject =
        JSONObject()
            .put("key", item.key)
            .put("relativePath", item.relativePath)
            .put("ownerPackage", item.ownerPackage)
            .put("mimeType", item.mimeType)
            .put("sizeBytes", item.sizeBytes)
            .put("trashed", item.trashed)
            .put("pending", item.pending)

    private companion object {
        const val UNKNOWN_OWNER = "(not given)"
    }
}
