package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Safety scanning's messages (internal #534), against docs/dashboard/api.md "Managed phones". */
class SafetyTest {

    private val policy = JSONObject("""{"version": 1, "remove": false}""")

    @Test
    fun anOlderBoxsPolicyMeansNoScanning() {
        assertFalse(BoxPolicy.from(policy).safetyScan)
    }

    @Test
    fun readsScanningOn() {
        assertTrue(BoxPolicy.from(JSONObject(policy.toString()).put("safety_scan", true)).safetyScan)
    }

    @Test
    fun fullAccessWaitsForTheScanner() {
        val report = SafetyReport.of(MediaAccessState(granted = true, readable = true, allFiles = true))

        assertEquals(SafetyReport.State.WAITING, report.state)
        assertTrue(report.reasons.isEmpty())
    }

    @Test
    fun noGrantIsNoPermission() {
        val report = SafetyReport.of(MediaAccessState(granted = false, readable = true, allFiles = true))

        assertEquals(SafetyReport.State.NO_PERMISSION, report.state)
    }

    @Test
    fun aGrantThatCantReadIsNoPermission() {
        val report = SafetyReport.of(MediaAccessState(granted = true, readable = false, allFiles = true))

        assertEquals(SafetyReport.State.NO_PERMISSION, report.state)
    }

    @Test
    fun noPermissionComesBeforeAllFiles() {
        val report = SafetyReport.of(MediaAccessState(granted = false, readable = false, allFiles = false))

        assertEquals(SafetyReport.State.NO_PERMISSION, report.state)
    }

    @Test
    fun withoutAllFilesItIsDegradedAndSaysWhy() {
        val report = SafetyReport.of(MediaAccessState(granted = true, readable = true, allFiles = false))

        assertEquals(SafetyReport.State.DEGRADED, report.state)
        assertEquals(setOf(SafetyReport.Reason.NO_ALL_FILES), report.reasons)
    }

    @Test
    fun theHeartbeatCarriesStateAndReasons() {
        val json = JSONObject()

        SafetyReport(SafetyReport.State.DEGRADED, setOf(SafetyReport.Reason.NO_ALL_FILES)).addTo(json)

        assertEquals("degraded", json.getString("safety_state"))
        assertEquals("no_all_files", json.getJSONArray("safety_reasons").getString(0))
    }

    @Test
    fun offHasNoReasons() {
        val json = JSONObject()

        SafetyReport.OFF.addTo(json)

        assertEquals("off", json.getString("safety_state"))
        assertEquals(0, json.getJSONArray("safety_reasons").length())
    }

    @Test
    fun reasonsGoOnlyWithDegraded() {
        assertThrows(IllegalArgumentException::class.java) {
            SafetyReport(SafetyReport.State.WAITING, setOf(SafetyReport.Reason.NO_ALL_FILES))
        }
        assertThrows(IllegalArgumentException::class.java) {
            SafetyReport(SafetyReport.State.DEGRADED, emptySet())
        }
    }

    private val fullAccess = MediaAccessState(granted = true, readable = true, allFiles = true)

    @Test
    fun aFailedModelIsDegradedAndSaysWhy() {
        val report = SafetyReport.of(fullAccess, models = listOf(
            ModelState.ready("marqo"),
            ModelState.failed("nudenet", ModelState.Reason.SELF_CHECK),
        ))

        assertEquals(SafetyReport.State.DEGRADED, report.state)
        assertEquals(setOf(SafetyReport.Reason.MODEL_FAILED), report.reasons)
    }

    @Test
    fun everyModelReadyIsScanning() {
        val report = SafetyReport.of(fullAccess, models = listOf(ModelState.ready("marqo"), ModelState.ready("siglip")))

        assertEquals(SafetyReport.State.SCANNING, report.state)
    }

    @Test
    fun aModelOnItsWayWaits() {
        val report = SafetyReport.of(fullAccess, models = listOf(
            ModelState.checking("marqo"),
            ModelState.downloading("siglip", received = 10, size = 100),
        ))

        assertEquals(SafetyReport.State.WAITING, report.state)
    }

    @Test
    fun aModelPhotosDontWaitForDoesntHoldUpScanning() {
        val models = listOf(ModelState.ready("marqo"), ModelState.downloading("hap", received = 10, size = 100))

        assertEquals(SafetyReport.State.SCANNING, SafetyReport.of(fullAccess, models = models, needed = setOf("marqo")).state)
        assertEquals(SafetyReport.State.WAITING, SafetyReport.of(fullAccess, models = models, needed = setOf("marqo", "ocr")).state)
        assertEquals(SafetyReport.State.WAITING, SafetyReport.of(fullAccess, models = emptyList()).state)
    }

    @Test
    fun readingWordsStandsAsWhatItNeeds() {
        val needed = setOf("det", "rec")
        val ready = listOf(ModelState.ready("det"), ModelState.ready("rec"), ModelState.failed("hap", ModelState.Reason.MISMATCH))

        fun kind(models: List<ModelState>, list: Boolean = true) = ModelState.reading(needed, models, list).kind

        assertEquals("ocr", ModelState.reading(needed, ready, list = true).model)
        assertEquals(ModelState.Kind.READY, kind(ready))
        assertEquals(ModelState.Kind.FAILED, kind(ready, list = false))
        assertEquals(ModelState.Kind.CHECKING, kind(listOf(ModelState.ready("det"), ModelState.checking("rec"))))
        assertEquals(ModelState.Kind.CHECKING, kind(listOf(ModelState.ready("det"))))
        assertEquals(
            ModelState.Reason.SELF_CHECK,
            ModelState.reading(needed, listOf(ModelState.ready("det"), ModelState.failed("rec", ModelState.Reason.SELF_CHECK)), list = true).reason,
        )
    }

    @Test
    fun theBoxSaysWhatNotToFlag() {
        val policy = JSONObject().put("version", 1).put("remove", false)

        assertEquals(emptySet<String>(), BoxPolicy.from(policy).safetyOff)
        assertEquals(setOf("drugs", "profanity"), BoxPolicy.from(policy.put("safety_off", JSONArray(listOf("drugs", "profanity")))).safetyOff)
    }

    @Test
    fun withoutAllFilesAndWithAFailedModelBothReasonsAreSaid() {
        val report = SafetyReport.of(
            MediaAccessState(granted = true, readable = true, allFiles = false),
            models = listOf(ModelState.failed("siglip", ModelState.Reason.MISMATCH)),
        )

        assertEquals(setOf(SafetyReport.Reason.NO_ALL_FILES, SafetyReport.Reason.MODEL_FAILED), report.reasons)
    }

    @Test
    fun noPermissionStillCarriesTheModels() {
        val report = SafetyReport.of(
            MediaAccessState(granted = false, readable = false, allFiles = true),
            models = listOf(ModelState.failed("siglip", ModelState.Reason.MISMATCH)),
        )

        assertEquals(SafetyReport.State.NO_PERMISSION, report.state)
        assertEquals(1, report.models.size)
    }

    @Test
    fun theHeartbeatCarriesEachModel() {
        val json = JSONObject()

        SafetyReport.of(fullAccess, models = listOf(
            ModelState.ready("marqo"),
            ModelState.downloading("siglip", received = 10, size = 100),
            ModelState.failed("nudenet", ModelState.Reason.UNLOADABLE),
        )).addTo(json)

        val models = json.getJSONArray("safety_models")
        assertEquals(mapOf("model" to "marqo", "state" to "ready"), models.getJSONObject(0).fields())
        assertEquals(
            mapOf("model" to "siglip", "state" to "downloading", "received" to 10L, "size" to 100L),
            models.getJSONObject(1).fields(),
        )
        assertEquals(mapOf("model" to "nudenet", "state" to "failed", "reason" to "unloadable"), models.getJSONObject(2).fields())
    }

    @Test
    fun offSaysNothingOfModels() {
        val json = JSONObject()

        SafetyReport.OFF.addTo(json)

        assertFalse(json.has("safety_models"))
    }

    @Test
    fun aModelStateIsWhole() {
        assertThrows(IllegalArgumentException::class.java) { ModelState.downloading("siglip", received = 101, size = 100) }
        assertThrows(IllegalArgumentException::class.java) { ModelState.downloading("siglip", received = -1, size = 100) }
    }

    /** Unit tests compile against Android's org.json, which has no toMap(). */
    private fun JSONObject.fields(): Map<String, Any> = keys().asSequence().associateWith { get(it) }
}
