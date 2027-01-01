package org.optigate.app.core

/**
 * Turns one photo's scores into a verdict (internal #534, design note 4.3-4.4 and
 * 5): the nudity models first, and both of them agreeing ends it; then SigLIP's
 * categories, each flagged at `sceneThreshold` or over (design note 5:
 * 0.95 to start, owner 2026-11-27). The highest flagged category names an
 * other-path verdict. A category a parent turned
 * off (`off`) flags nothing; nudity can't be turned off.
 */
class VerdictRule(
    val level: CautionLevel,
    private val sceneThreshold: Float,
    private val off: () -> Set<String> = { emptySet() },
) {

    init {
        require(sceneThreshold > 0f && sceneThreshold <= 1f) { "a share threshold in 0..1" }
    }

    fun nudity(scores: NudityScores): Nudity = level.nudity(scores)

    fun sexualPath(photo: ScannedPhoto): Verdict = Verdict.SexualPath(photo.record(NUDITY, level))

    /**
     * A photo seen in each of its views: sexual in any is sexual, then
     * flagged in any is flagged. `scenes`: SigLIP's shares, a view at a time.
     */
    fun of(photo: ScannedPhoto, views: List<NudityScores>, scenes: Sequence<Map<String, Float>>): PhotoVerdict {
        val most = views.maxOfOrNull(::nudity) ?: Nudity.NONE

        if (most == Nudity.AGREED) {
            return PhotoVerdict(sexualPath(photo), sendable = false)
        }

        val flagged = scenes.map { of(photo, it) }.firstOrNull { it != Verdict.Clean }

        return PhotoVerdict(flagged ?: Verdict.Clean, sendable = most == Nudity.NONE)
    }

    /** `shares`: SigLIP's share per category, neutral included. */
    fun of(photo: ScannedPhoto, shares: Map<String, Float>): Verdict {
        val flagged = shares.filterKeys { it in FLAGGED - off() }.filterValues { it >= sceneThreshold }.maxByOrNull { it.value }

        return if (flagged == null) Verdict.Clean else Verdict.OtherFlag(photo.record(flagged.key, level), MediaRef(photo.item.key))
    }

    /**
     * A verdict with the picture's words (slice 3c): they can flag a picture
     * that shows nothing, and add to what one is flagged for, never take it
     * off the sexual path.
     */
    fun withWords(verdict: Verdict, photo: ScannedPhoto, words: PictureWords?): Verdict =
        when {
            words == null -> verdict
            verdict is Verdict.SexualPath -> Verdict.SexualPath(added(verdict.record, words))
            verdict is Verdict.OtherFlag -> Verdict.OtherFlag(added(verdict.record, words), verdict.media)
            words.categories.isEmpty() -> Verdict.Clean
            else -> Verdict.OtherFlag(flagged(photo, words), MediaRef(photo.item.key))
        }

    private fun added(record: TextRecord, words: PictureWords): TextRecord {
        val categories = SafetyCategory.sorted(words.categories + record.categories)

        return record.copy(category = categories.first(), categories = categories, words = words)
    }

    private fun flagged(photo: ScannedPhoto, words: PictureWords): TextRecord {
        val categories = SafetyCategory.sorted(words.categories)

        return photo.record(categories.first(), level).copy(categories = categories, flaggedBy = FlaggedBy.WORDS, words = words)
    }

    companion object {
        const val NUDITY = SafetyCategory.NUDITY
        const val SCENE_THRESHOLD = 0.95f

        /**
         * SigLIP's categories that flag a photo (safety-models/prompts.txt).
         * "neutral" never does, nor does "violence" (owner, 2026-11-29): it
         * flagged 1 in 10 ordinary photos with people. It stays for words.
         */
        val FLAGGED = setOf("weapons", "drugs")
    }
}

/** A found photo once opened: its dimensions and keyed content hash, for its record. */
class ScannedPhoto(val item: FoundItem, val width: Int, val height: Int, val contentHash: String) {

    fun record(category: String, level: CautionLevel): TextRecord =
        TextRecord(
            category = category,
            foundMs = item.foundMs,
            source = item.source.key,
            name = item.name,
            folder = item.folder,
            mimeType = item.mimeType,
            sizeBytes = item.sizeBytes,
            width = width,
            height = height,
            contentHash = contentHash,
            level = level.name,
            datedMs = item.datedMs,
        )
}
