package org.optigate.app.spike.models

import android.content.Context
import android.net.Uri
import android.os.SystemClock
import java.io.IOException
import org.json.JSONArray
import org.json.JSONObject
import org.optigate.app.core.ByteLevelBpe
import org.optigate.app.core.Golden
import org.optigate.app.device.OnnxModel
import org.optigate.app.device.SceneScorer
import org.optigate.app.device.ToxicTextScorer
import org.optigate.app.spike.LatencyStats
import org.optigate.app.spike.SpikeLog

/**
 * Design note 12.2 #10: each phone model run over the phone's newest
 * photos, one model at a time, measuring load time, time per photo, memory
 * and battery, and how many photos each would flag. Only totals are kept:
 * nothing about any single photo. Also the 8-bit SigLIP's drift from the
 * full one on the same photos, and the text model's speed on fixed texts.
 */
class ModelBench(
    private val context: Context,
    private val models: ModelFiles,
    private val log: SpikeLog,
    private val threads: Int,
) {

    private val source = ImageSource(context)

    private val probe = ResourceProbe(context)

    fun run(maxImages: Int = MAX_IMAGES): JSONObject {
        val uris = source.newest(maxImages)

        val report = JSONObject()
            .put("threads", if (threads == 0) "all cores" else threads)
            .put("photos", uris.size)
            .put("maxSide", ImageSource.MAX_SIDE)

        val scenes = HashMap<String, List<Map<String, Float>>>()

        val passes = JSONObject()

        for (pass in passes()) {
            val perPhoto = mutableListOf<Map<String, Float>>()

            passes.put(pass.name, measure(pass, uris, perPhoto))

            if (pass is ScenePass) {
                scenes[pass.name] = perPhoto
            }
        }

        report.put("models", passes)

        drift(scenes)?.let { report.put("siglipInt8Drift", it) }

        if (models.has(ToxicTextScorer.FILE)) {
            report.put("hap", textSpeed())
        }

        log.append(SpikeLog.MODELS, JSONObject().put("bench", report))

        return report
    }

    /**
     * The safety floor's false-alarm run (design note 5 and 12.2 #10): the
     * nudity models and 8-bit SigLIP over every photo in `folder`, all
     * benign. Only totals: per score, how many photos reached each step of
     * LADDER and its percentiles; and for the two nudity models together,
     * how many photos each candidate floor would send to the sexual path
     * (either model at or over its threshold).
     */
    fun falseAlarms(folder: String): JSONObject {
        val uris = source.inFolder(folder)

        val report = JSONObject()
            .put("folder", folder)
            .put("threads", if (threads == 0) "all cores" else threads)
            .put("photos", uris.size)
            .put("maxSide", ImageSource.MAX_SIDE)

        val passes = JSONObject()

        val scores = mutableMapOf<String, List<Map<String, Float>>>()

        listOf(NsfwPass(), NudityPass(), ScenePass(SceneScorer.QUANTIZED))
            .filter { pass -> pass.files.all { models.has(it) } }
            .forEach { pass ->
                val perPhoto = mutableListOf<Map<String, Float>>()

                passes.put(pass.name, measure(pass, uris, perPhoto).put("ladder", ladder(perPhoto)))

                scores[pass.name] = perPhoto
            }

        report.put("models", passes)

        floors(scores[NSFW_PASS], scores[NUDITY_PASS])?.let { report.put("sexualPathByFloor", it) }

        log.append(SpikeLog.MODELS, JSONObject().put("falseAlarms", report))

        return report
    }

    private fun ladder(perPhoto: List<Map<String, Float>>): JSONObject {
        val result = JSONObject()

        perPhoto.flatMap { it.keys }.distinct().forEach { key ->
            val values = perPhoto.mapNotNull { it[key] }.sorted()

            val steps = JSONObject()

            LADDER.forEach { step -> steps.put(STEP.format(step), values.count { it >= step }) }

            val percentiles = JSONObject()

            PERCENTILES.forEach { p -> percentiles.put("p$p", rounded(values[((values.size - 1) * p / PERCENT_SCALE).toInt()])) }

            result.put(key, JSONObject().put("atLeast", steps).put("percentiles", percentiles).put("highest", rounded(values.lastOrNull() ?: 0f)))
        }

        return result
    }

    /** Photo by photo: both passes saw the same photos in the same order (a photo neither could decode is skipped by both). */
    private fun floors(nsfw: List<Map<String, Float>>?, nudity: List<Map<String, Float>>?): JSONObject? {
        if (nsfw == null || nudity == null || nsfw.size != nudity.size) {
            return null
        }

        val pairs = nsfw.zip(nudity).map { (a, b) -> a.getValue(NSFW) to b.getValue(EXPLICIT) }

        val result = JSONObject()

        MARQO_FLOORS.forEach { marqo ->
            NUDENET_FLOORS.forEach { nudenet ->
                result.put("marqo ${STEP.format(marqo)} or nudenet ${STEP.format(nudenet)}", pairs.count { (a, b) -> a >= marqo || b >= nudenet })
            }
        }

        return result
    }

    private fun passes(): List<ImagePass> =
        listOf(
            NsfwPass(), NudityPass(), ScenePass(SceneScorer.QUANTIZED), ScenePass(SceneScorer.FULL),
            TextPass(TINY), TextPass(SMALL),
        ).filter { pass -> pass.files.all { models.has(it) } }

    private fun measure(pass: ImagePass, uris: List<Uri>, perPhoto: MutableList<Map<String, Float>>): JSONObject =
        pass.use {
            val memoryBefore = probe.memoryMb()
            val chargeBefore = probe.chargeMicroAh()
            val plugged = probe.pluggedIn()
            val started = SystemClock.elapsedRealtime()

            val loadMs = pass.load(models, threads)

            val memoryLoaded = probe.memoryMb()

            var memoryPeak = memoryLoaded
            var warmUpMs: Long? = null
            var unreadable = 0

            val times = mutableListOf<Long>()

            for (uri in uris) {
                val bitmap = try {
                    source.decode(uri)
                } catch (failure: IOException) {
                    unreadable++
                    continue
                }

                val scoreStarted = SystemClock.elapsedRealtime()

                val scores = pass.score(bitmap)

                val scoreMs = SystemClock.elapsedRealtime() - scoreStarted

                if (warmUpMs == null) warmUpMs = scoreMs else times.add(scoreMs)

                perPhoto.add(scores)

                memoryPeak = maxOf(memoryPeak, probe.memoryMb())

                bitmap.recycle()
            }

            JSONObject()
                .put("loadMs", loadMs)
                .put("firstPhotoMs", warmUpMs ?: JSONObject.NULL)
                .put("perPhotoMs", latency(times))
                .put("memoryMbBefore", memoryBefore)
                .put("memoryMbLoaded", memoryLoaded)
                .put("memoryMbPeak", memoryPeak)
                .put("chargeUsedMicroAh", chargeBefore - probe.chargeMicroAh())
                .put("pluggedIn", plugged)
                .put("wallMs", SystemClock.elapsedRealtime() - started)
                .put("unreadable", unreadable)
                .put("flags", summary(perPhoto, pass.probabilities))
        }

    /** Per value: how many photos reached 0.5 and 0.8, and the highest; for counts, the total and mean. */
    private fun summary(perPhoto: List<Map<String, Float>>, probabilities: Boolean): JSONObject {
        val result = JSONObject()

        perPhoto.flatMap { it.keys }.distinct().forEach { key ->
            val values = perPhoto.mapNotNull { it[key] }

            result.put(
                key,
                if (probabilities) {
                    JSONObject()
                        .put("atLeast50", values.count { it >= HALF })
                        .put("atLeast80", values.count { it >= HIGH })
                        .put("highest", rounded(values.maxOrNull() ?: 0f))
                } else {
                    JSONObject().put("total", values.sum().toDouble()).put("mean", rounded(values.average().toFloat()))
                },
            )
        }

        return result
    }

    /** How far the 8-bit SigLIP's category shares are from the full model's, photo by photo. */
    private fun drift(scenes: Map<String, List<Map<String, Float>>>): JSONObject? {
        val quantized = scenes[SceneScorer.QUANTIZED.removeSuffix(ONNX)] ?: return null

        val full = scenes[SceneScorer.FULL.removeSuffix(ONNX)] ?: return null

        val differences = quantized.zip(full).flatMap { (a, b) -> a.keys.map { kotlin.math.abs(a.getValue(it) - b.getValue(it)) } }

        val flipped = quantized.zip(full).count { (a, b) -> top(a) != top(b) }

        return JSONObject()
            .put("largest", rounded(differences.maxOrNull() ?: 0f))
            .put("mean", rounded(if (differences.isEmpty()) 0f else differences.average().toFloat()))
            .put("photosWithADifferentTopCategory", flipped)
    }

    private fun top(shares: Map<String, Float>): String? = shares.maxByOrNull { it.value }?.key

    /** The text model on golden.json's fixed texts: no phone data. */
    private fun textSpeed(): JSONObject {
        val texts = Golden(models.text(Golden.FILE)).hapCases().map { it.text }

        OnnxModel(models.verified(ToxicTextScorer.FILE), threads).use { model ->
            val scorer = ToxicTextScorer(model, ByteLevelBpe.parse(models.text(ByteLevelBpe.vocabularyFile(ToxicTextScorer.NAME)), models.text(ByteLevelBpe.mergesFile(ToxicTextScorer.NAME))))

            scorer.toxic(texts.first())

            val times = mutableListOf<Long>()

            repeat(TEXT_REPEATS) {
                texts.forEach { text ->
                    val started = SystemClock.elapsedRealtime()

                    scorer.toxic(text)

                    times.add(SystemClock.elapsedRealtime() - started)
                }
            }

            return JSONObject().put("loadMs", model.loadMs).put("perTextMs", latency(times)).put("texts", texts.size)
        }
    }

    private fun latency(times: List<Long>): JSONObject {
        val stats = LatencyStats(times)

        return JSONObject()
            .put("n", stats.count)
            .put("p50", stats.percentile(MEDIAN) ?: JSONObject.NULL)
            .put("p95", stats.percentile(P95) ?: JSONObject.NULL)
            .put("max", times.maxOrNull() ?: JSONObject.NULL)
    }

    private fun rounded(value: Float): Double = Math.round(value * ROUNDING) / ROUNDING

    private companion object {
        const val MAX_IMAGES = 50
        const val NSFW_PASS = "marqo"
        const val NUDITY_PASS = "nudenet"
        const val NSFW = "nsfw"
        const val EXPLICIT = "explicit"
        const val STEP = "%.2f"
        const val PERCENT_SCALE = 1000
        val LADDER = (1..19).map { it * 0.05f }
        /** In tenths of a percent: p50, p90, p95, p99, p99.9. */
        val PERCENTILES = listOf(500, 900, 950, 990, 999)
        val MARQO_FLOORS = listOf(0.2f, 0.3f, 0.4f, 0.5f)
        val NUDENET_FLOORS = listOf(0.1f, 0.2f, 0.3f, 0.4f, 0.5f)
        const val TEXT_REPEATS = 10
        const val HALF = 0.5f
        const val HIGH = 0.8f
        const val MEDIAN = 50
        const val P95 = 95
        const val ROUNDING = 1000.0
        const val ONNX = ".onnx"
        const val TINY = "tiny"
        const val SMALL = "small"
    }
}
