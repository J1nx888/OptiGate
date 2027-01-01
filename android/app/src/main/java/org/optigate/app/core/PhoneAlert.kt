package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * One safety alert as the phone sends it (internal #534 slice 2e, design note
 * 7.1): text and numbers only, never a picture. A possibly sexual item
 * and an item flagged for something else carry their TextRecord; an item
 * deleted before it could be checked carries only its name, where it was
 * and when it went; a flagged photo that never reached the box, nothing.
 * `id` is the phone's own, so one sent twice is kept once.
 */
class PhoneAlert private constructor(
    val id: String,
    private val kind: Kind,
    private val category: String?,
    private val foundMs: Long,
    record: JSONObject,
) {

    /** A path has no longest length: cut here, so one kept by an older version goes out cut too (internal #819). */
    private val record: JSONObject = record.apply {
        CUT_FIELDS.filter { optString(it).length > MAX_FIELD }.forEach { put(it, getString(it).take(MAX_FIELD)) }
    }

    init {
        require(ID.matches(id)) { "an alert's id is a short word" }
        require((category != null) == kind.finding) { "a finding names its category, and only a finding" }
    }

    enum class Kind(val key: String, val finding: Boolean) {
        SEXUAL_PATH("sexual_path", true),
        OTHER_FLAG("other_flag", true),
        DELETED_UNSCANNED("deleted_unscanned", false),
        QUEUE_EXPIRED("queue_expired", false),
        ;

        companion object {
            fun of(key: String): Kind = entries.first { it.key == key }
        }
    }

    /** A text message's or a search's alert as it goes again, with those after it (internal #535); the box adds them once. */
    fun withAfter(after: List<Said>): PhoneAlert {
        require(kind == Kind.OTHER_FLAG && (record.optBoolean(MESSAGE) || record.optBoolean(SEARCH))) {
            "only a text message or a search has words after"
        }
        require(after.size <= AfterWait.MOST) { "at most ${AfterWait.MOST} texts after" }

        val withAfter = JSONObject(record.toString()).put(AFTER, JSONArray(after.map { it.line() }))

        return PhoneAlert(id, kind, category, foundMs, withAfter)
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put("id", id)
            .put("kind", kind.key)
            .put("category", category ?: JSONObject.NULL)
            .put("found_ms", foundMs)
            .put("record", record)

    companion object {
        /** The box takes at most this many in one request. */
        const val MAX_PER_REQUEST = 50

        /** The box takes at most 256 KB (dashboard/managed_api.py). */
        const val MAX_BATCH_BYTES = 240 * 1024
        private const val SEPARATOR_BYTES = 2

        /** The box keeps this much of a name, a folder or a type; one before internal #819 refuses the whole batch over it. */
        const val MAX_FIELD = 512
        private val CUT_FIELDS = listOf("name", "folder", "mime_type")

        private val ID = Regex("[A-Za-z0-9-]{1,64}")

        private const val MESSAGE = "message"
        private const val SEARCH = "search"
        private const val AFTER = "after"

        /** The texts before a flagged one that its alert carries (owner, 2026-12-03). */
        const val MOST_BEFORE = 5

        /**
         * A text message flagged for its words (internal #535, design note 11.1):
         * who with, which way, when and its text, every category, and the
         * texts before it. One the 60-day history found says so, dated by
         * the text; one from it has its texts after already.
         */
        fun message(
            id: String,
            message: TextMessage,
            categories: List<String>,
            before: List<Said>,
            foundMs: Long,
            setup: Boolean = false,
            after: List<Said>? = null,
        ): PhoneAlert {
            require(categories.isNotEmpty()) { "a flagged text says what for" }

            val record = JSONObject()
                .put(MESSAGE, true)
                .put("source", message.source.key)
                .put("direction", message.direction.key)
                .put("party", message.party.take(TextMessage.MAX_TEXT))
                .put("text", message.text.take(TextMessage.MAX_TEXT))
                .put("sent_ms", message.sentMs)
                .put("categories", JSONArray(categories))
                .put("flagged_by", FlaggedBy.WORDS.key)
                .put("before", JSONArray(before.takeLast(MOST_BEFORE).map { it.line() }))

            if (setup) addSetup(record, message.sentMs)
            if (after != null) record.put(AFTER, JSONArray(after.take(AfterWait.MOST).map { it.line() }))

            return PhoneAlert(id, Kind.OTHER_FLAG, categories.first(), foundMs, record)
        }

        /**
         * A search flagged for its words (internal #535, design note 11.2): the
         * query, when it was read, the browser and the search engine, every
         * category, and the searches before it.
         */
        fun search(id: String, search: Search, categories: List<String>, before: List<Said>, foundMs: Long): PhoneAlert {
            require(categories.isNotEmpty()) { "a flagged search says what for" }

            val record = search.toJson()
                .put(SEARCH, true)
                .put("categories", JSONArray(categories))
                .put("flagged_by", FlaggedBy.WORDS.key)
                .put("before", JSONArray(before.takeLast(MOST_BEFORE).map { it.line() }))

            return PhoneAlert(id, Kind.OTHER_FLAG, categories.first(), foundMs, record)
        }

        /** The alert a verdict raises; none for a clean photo. */
        fun of(verdict: Verdict, id: String): PhoneAlert? =
            when (verdict) {
                Verdict.Clean -> null
                is Verdict.SexualPath -> finding(id, Kind.SEXUAL_PATH, verdict.record)
                is Verdict.OtherFlag -> finding(id, Kind.OTHER_FLAG, verdict.record)
            }

        fun deleted(
            id: String,
            source: String,
            name: String,
            folder: String,
            sizeBytes: Long,
            foundMs: Long,
            vanishedMs: Long,
            datedMs: Long? = null,
        ): PhoneAlert =
            PhoneAlert(
                id, Kind.DELETED_UNSCANNED, null, foundMs,
                JSONObject()
                    .put("source", source)
                    .put("name", name)
                    .put("folder", folder)
                    .put("size_bytes", sizeBytes)
                    .put("vanished_ms", vanishedMs)
                    .also { addSetup(it, datedMs) },
            )

        /** A flagged photo wasn't sent in time: nothing about it. */
        fun expired(id: String, expiredMs: Long): PhoneAlert =
            PhoneAlert(id, Kind.QUEUE_EXPIRED, null, expiredMs, JSONObject())

        /** As kept in the ledger's outbox. */
        fun fromJson(json: JSONObject): PhoneAlert =
            PhoneAlert(
                json.getString("id"),
                Kind.of(json.getString("kind")),
                if (json.isNull("category")) null else json.getString("category"),
                json.getLong("found_ms"),
                json.getJSONObject("record"),
            )

        /** The first of these that one request may hold: the box reads no larger one into memory. */
        fun fitting(alerts: List<PhoneAlert>): List<PhoneAlert> {
            var bytes = 0

            return alerts.take(MAX_PER_REQUEST).takeWhile { alert ->
                bytes += alert.toJson().toString().toByteArray().size + SEPARATOR_BYTES
                bytes <= MAX_BATCH_BYTES
            }
        }

        /** The request body for a batch. */
        fun body(alerts: List<PhoneAlert>): ByteArray {
            require(alerts.size in 1..MAX_PER_REQUEST) { "1 to $MAX_PER_REQUEST alerts at once" }

            return JSONObject().put("alerts", JSONArray(alerts.map { it.toJson() })).toString().toByteArray()
        }

        /** The ids the box says it now holds. */
        fun received(answer: JSONObject): Set<String> {
            val ids = answer.getJSONArray("received")

            return (0 until ids.length()).map { ids.getString(it) }.toSet()
        }

        private fun finding(id: String, kind: Kind, record: TextRecord): PhoneAlert =
            PhoneAlert(
                id, kind, record.category, record.foundMs,
                JSONObject()
                    .put("source", record.source)
                    .put("name", record.name)
                    .put("folder", record.folder)
                    .put("mime_type", record.mimeType)
                    .put("size_bytes", record.sizeBytes)
                    .put("width", record.width)
                    .put("height", record.height)
                    .put("content_hash", record.contentHash)
                    .put("level", record.level)
                    .also { addWords(it, record) }
                    .also { addSetup(it, record.datedMs) }
                    .also { addVideo(it, record.video) },
            )

        /** One the 60-day setup scan found (slice 3e): an older box knows neither field. */
        private fun addSetup(json: JSONObject, datedMs: Long?) {
            datedMs ?: return

            json.put("setup", true).put("dated_ms", datedMs)
        }

        /** A video's (step 4b): an older box knows none of these. */
        private fun addVideo(json: JSONObject, video: VideoFacts?) {
            video ?: return

            json.put("video", true)
                .put("duration_ms", video.durationMs)
                .put("frames_checked", video.framesChecked)
                .put("flagged_at_ms", JSONArray(video.flaggedAtMs))

            if (video.frameOnly) json.put("frame_only", true)
            if (video.fileChanged) json.put("file_changed", true)
        }

        /** Nothing more for a picture without words: an older box knows only the fields above. */
        private fun addWords(json: JSONObject, record: TextRecord) {
            val words = record.words ?: return

            json.put("words", words.text)
                .put("flagged_lines", JSONArray(words.flagged))
                .put("categories", JSONArray(record.categories))
                .put("flagged_by", record.flaggedBy.key)
        }
    }
}
