package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * How much each reader of texts and searches read since scanning was
 * turned on (internal #535, design note 11.3): a count, and when it last read
 * one, never what. A reader at 0 while the others count has gone blind.
 * The conversations the phone filter sent the box are counted the same way
 * (`conversation`, step 7), where 0 is usual.
 */
class ReadCounts private constructor(private val reads: Map<String, Read>) {

    init {
        require(READERS.containsAll(reads.keys)) { "only known readers are counted" }
    }

    /** One reader's count, and when it last read one (the phone's clock). */
    private class Read(val count: Long, val lastMs: Long) {

        init {
            require(count > 0) { "a reader is kept once it read one" }
            require(lastMs >= 0) { "a read's time is the phone's, in milliseconds" }
        }

        fun toJson(): JSONObject = JSONObject().put(COUNT, count).put(LAST_MS, lastMs)
    }

    /** These words, read at `nowMs`, added to their readers' counts. */
    fun heard(said: List<Said>, nowMs: Long): ReadCounts {
        if (said.isEmpty()) {
            return this
        }

        val added = said.groupingBy { it.reader() }.eachCount()

        val counted = (reads.keys + added.keys).associateWith { reader ->
            val count = added[reader]

            if (count == null) {
                reads.getValue(reader)
            } else {
                Read((reads[reader]?.count ?: 0L) + count, nowMs)
            }
        }

        return ReadCounts(counted)
    }

    /** One more conversation the box took to judge, at `nowMs`. */
    fun windowSent(nowMs: Long): ReadCounts =
        ReadCounts(reads + (CONVERSATION to Read((reads[CONVERSATION]?.count ?: 0L) + 1, nowMs)))

    /** For the heartbeat: every reader, at 0 with no time before its first. */
    fun addTo(json: JSONObject) {
        val items = READERS.map { reader ->
            val read = reads[reader]

            JSONObject()
                .put(READER, reader)
                .put(COUNT, read?.count ?: 0L)
                .put(LAST_MS, read?.lastMs ?: JSONObject.NULL)
        }

        json.put(FIELD, JSONArray(items))
    }

    /** As the phone keeps them. */
    fun toJson(): JSONObject {
        val json = JSONObject()

        reads.forEach { (reader, read) -> json.put(reader, read.toJson()) }

        return json
    }

    companion object {
        const val FIELD = "safety_reads"

        private const val READER = "reader"
        private const val COUNT = "count"
        private const val LAST_MS = "last_ms"

        /** The conversations sent to the box to be judged (internal #535 step 7). */
        const val CONVERSATION = "conversation"

        /** The texts' sources, the browsers and the conversations sent: their keys don't overlap. */
        val READERS: List<String> = MessageSource.entries.map { it.key } + Browser.entries.map { it.key } + CONVERSATION

        val NONE = ReadCounts(emptyMap())

        /** As the phone kept them; a reader the app no longer has is dropped. */
        fun fromJson(json: JSONObject): ReadCounts {
            val kept = json.keys().asSequence().filter { it in READERS }.associateWith { reader ->
                val read = json.getJSONObject(reader)

                Read(read.getLong(COUNT), read.getLong(LAST_MS))
            }

            return ReadCounts(kept)
        }

        /** As the phone kept them, or none when what it kept can't be read. */
        fun fromText(text: String?): ReadCounts {
            if (text == null) {
                return NONE
            }

            return try {
                fromJson(JSONObject(text))
            } catch (failure: JSONException) {
                NONE
            } catch (failure: IllegalArgumentException) {
                NONE
            }
        }
    }
}
