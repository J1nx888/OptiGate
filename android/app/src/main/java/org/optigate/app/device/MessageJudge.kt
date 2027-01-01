package org.optigate.app.device

import org.optigate.app.core.SignFilter
import org.optigate.app.core.TextJudge
import org.optigate.app.core.WordList

/**
 * The judge for one round of texts (internal #535): the word list, with the
 * abuse model when it opens through its check. `complete` says whether it
 * did; the 60-day history waits for it, new texts don't. The phone filter
 * (`signs`, step 7) is there when its model opens through its check too.
 */
class MessageJudge(check: ModelCheck?, list: WordList, off: Set<String>) : AutoCloseable {

    private val model: OnnxModel? = check?.open(ToxicTextScorer.NAME)?.model

    private val abuse = if (check != null && model != null) ToxicTextScorer(model, check.tokenizer(ToxicTextScorer.NAME)) else null

    private val filterModel: OnnxModel? = check?.open(TextEmbedder.NAME)?.model

    val judge = TextJudge(list, abuse?.let { it::toxic }, off)

    val complete: Boolean = abuse != null

    val signs: SignFilter? =
        if (check != null && filterModel != null) {
            val embedder = TextEmbedder(filterModel, check.tokenizer(TextEmbedder.NAME))

            SignFilter(check.signs(), { text -> embedder.embedding(text) }, off)
        } else {
            null
        }

    override fun close() {
        model?.close()
        filterModel?.close()
    }
}
