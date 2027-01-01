package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The parts that read and split words (internal #534 step 3), on made-up data.
 * The real tokenizer files are compared with the original's token ids by
 * every self-check (GoldenCheck).
 */
class ByteLevelBpeTest {

    /** Each byte-level symbol on its own, the marks, and the pieces the merges below can make. */
    private val pieces = (('a'..'z') + ('A'..'Z') + ('0'..'9') + "'!?.Ġ".toList()).map { it.toString() } +
        listOf("he", "ll", "hell", "hello", "Ġw", "'t", "Ã", "©", "Ċ", "Â", "ł", "¡", "Ń", "!Â", "!â")

    private val vocabulary = (listOf("<s>", "</s>", "<unk>") + pieces).withIndex().associate { (id, piece) -> piece to id }

    private val bpe = ByteLevelBpe(vocabulary, listOf("#version: 0.2", "h e", "l l", "he ll", "hell o", "Ġ w", "' t", "! Â", "! â", ""))

    private fun read(text: String): List<String> = bpe.encode(text).map { id -> vocabulary.entries.first { it.value == id }.key }

    private fun pieces(text: String): List<String> = read(text).drop(1).dropLast(1)

    @Test
    fun aTextIsBetweenItsStartAndEnd() {
        assertEquals(listOf("<s>", "</s>"), read(""))
        assertEquals(listOf("<s>", "hello", "</s>"), read("hello"))
    }

    @Test
    fun theLowestRankedPairIsMergedFirst() {
        assertEquals(listOf("he", "l"), pieces("hel"))
        assertEquals(listOf("hell"), pieces("hell"))
        assertEquals(listOf("ll", "ll"), pieces("llll"))
    }

    @Test
    fun aWordTakesTheSpaceBeforeIt() {
        assertEquals(listOf("hello", "Ġw"), pieces("hello w"))
        assertEquals(listOf("a", "Ġ", "Ġw"), pieces("a  w"))
        assertEquals(listOf("a", "Ġ", "Ġ"), pieces("a  "))
    }

    @Test
    fun aContractionIsItsOwnPiece() {
        assertEquals(listOf("d", "o", "n", "'t"), pieces("don't"))
        assertEquals(listOf("D", "'", "T"), pieces("D'T"))
    }

    @Test
    fun digitsAndLettersAndMarksAreSplit() {
        assertEquals(listOf("a", "1", "!", "?"), pieces("a1!?"))
        assertEquals(listOf("hello", "!"), pieces("hello!"))
    }

    @Test
    fun aByteThatIsntPrintableHasItsStandIn() {
        assertEquals(listOf("Ã", "©"), pieces("é"))
        assertEquals(listOf("a", "Ċ", "a"), pieces("a\na"))
        assertEquals(listOf("Â", "¡"), pieces("\u00A1"))
        assertEquals(listOf("Â", "Ń"), pieces("\u00AD"))
    }

    @Test
    fun unicodesWhiteSpaceIsWhiteSpaceOnEveryEngine() {
        assertEquals(listOf("!", "Â", "ł"), pieces("!\u00A0"))
        assertEquals(listOf("!", "<unk>", "<unk>", "<unk>"), pieces("!\u2009"))
        assertEquals("not white space, so one word with the mark", "!Â", pieces("!\u00A1").first())
    }

    @Test
    fun aPieceOutsideTheVocabularyIsUnknown() {
        assertEquals(listOf("<unk>"), pieces("~"))
    }

    @Test
    fun itNeedsItsMarksAndMerges() {
        assertThrows(IllegalArgumentException::class.java) { ByteLevelBpe(vocabulary, listOf("#version: 0.2")) }
        assertThrows(IllegalArgumentException::class.java) { ByteLevelBpe(vocabulary - "<s>", listOf("h e")) }
    }

    @Test
    fun itReadsItsFiles() {
        val parsed = ByteLevelBpe.parse("""{"<s>": 0, "</s>": 1, "<unk>": 2, "h": 3, "he": 4}""", "#version: 0.2\nh e\n")

        assertEquals(listOf(0, 4, 3, 1), parsed.encode("heh"))
    }
}

class CtcDecoderTest {

    private val decoder = CtcDecoder(listOf("a", "b"))

    /** One step for each class, the likeliest at 1. */
    private fun scores(vararg classes: Int): FloatArray =
        classes.flatMap { best -> (0 until decoder.classes).map { if (it == best) 1f else 0f } }.toFloatArray()

    private fun decode(vararg classes: Int): String = decoder.decode(scores(*classes), classes.size)

    @Test
    fun repeatsCollapseAndABlankSeparates() {
        assertEquals("ab", decode(1, 1, 2, 2))
        assertEquals("aa", decode(1, 0, 1))
        assertEquals("", decode(0, 0))
    }

    @Test
    fun theLastClassIsASpace() {
        assertEquals(4, decoder.classes)
        assertEquals("a b", decode(1, 3, 2))
    }

    @Test
    fun theListIsOneCharacterALineWhateverItsLineEnds() {
        assertEquals(4, CtcDecoder.parse("a\r\nb\r\n").classes)
        assertEquals("b", CtcDecoder.parse("a\r\nb\r\n").decode(scores(2), 1))
    }

    @Test
    fun scoresThatDontFitAreRefused() {
        assertThrows(IllegalArgumentException::class.java) { decoder.decode(scores(1), 2) }
        assertThrows(IllegalArgumentException::class.java) { CtcDecoder(emptyList()) }
    }
}

class TextBoxFinderTest {

    private val width = 40
    private val height = 30

    /** A map of 0, with each rectangle (left, top, right, bottom) at its probability. */
    private fun map(vararg rectangles: Pair<List<Int>, Float>): FloatArray =
        FloatArray(width * height).also { values ->
            rectangles.forEach { (box, probability) ->
                for (y in box[1] until box[3]) {
                    for (x in box[0] until box[2]) {
                        values[y * width + x] = probability
                    }
                }
            }
        }

    private fun find(vararg rectangles: Pair<List<Int>, Float>, most: Int = TextBoxFinder.MAX_BOXES): List<TextBoxFinder.Box> =
        TextBoxFinder(maxBoxes = most).find(map(*rectangles), width, height)

    @Test
    fun aRegionIsFoundAndGrownOutwards() {
        val box = find(listOf(10, 10, 30, 16) to 0.9f).single()

        assertEquals(listOf(7, 7, 33, 19), listOf(box.left, box.top, box.right, box.bottom))
        assertEquals(0.9f, box.score, 1e-4f)
    }

    @Test
    fun itNeverGrowsPastTheEdges() {
        val box = find(listOf(0, 0, width, height) to 0.9f).single()

        assertEquals(listOf(0, 0, width, height), listOf(box.left, box.top, box.right, box.bottom))
    }

    @Test
    fun theLikeliestComeFirstAndOnlySoMany() {
        val found = find(listOf(2, 2, 12, 8) to 0.6f, listOf(20, 2, 30, 8) to 0.9f, listOf(2, 20, 12, 26) to 0.8f, most = 2)

        assertEquals(listOf(0.9f, 0.8f), found.map { it.score })
    }

    @Test
    fun tooFaintOrTooThinIsNotText() {
        assertTrue(find(listOf(10, 10, 30, 16) to 0.3f).isEmpty())
        assertTrue(find(listOf(10, 10, 30, 12) to 0.9f).isEmpty())
        assertTrue(find().isEmpty())
    }

    @Test
    fun regionsThatOnlyTouchAtACornerAreTwo() {
        assertEquals(2, find(listOf(2, 2, 10, 8) to 0.9f, listOf(10, 8, 18, 14) to 0.9f).size)
    }

    @Test
    fun aMapOfAnotherSizeIsRefused() {
        assertThrows(IllegalArgumentException::class.java) { TextBoxFinder().find(FloatArray(5), width, height) }
    }
}
