package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The word list's matching (internal #534 slice 3c), on harmless made-up entries. */
class WordListTest {

    private val list = WordList.parse(
        "violence\tpurple elephant\nviolence\tkiwi\ndrugs\tblue lamp\nprofanity\tfiddle\nself_harm\tban ana\n" +
            "bullying\tred\nmild\tfudge\nexcept\tkiwi bird\nbullying\tbo at\nbullying\tox\n",
    )

    private fun categories(text: String): Set<String> = list.match(text).categories

    private fun matches(text: String): Boolean = "violence" in categories(text)

    @Test
    fun wholeWordsMatchWhateverTheirCapitalsAndMarks() {
        assertTrue(matches("a PURPLE, elephant!"))
        assertTrue(matches("puŕple ele’phant"))
        assertTrue(matches("ki\u0301wi"))
        assertTrue(matches("ki\u2019wi"))
        assertFalse(matches("purple elephants"))
        assertFalse(matches("elephant purple"))
        assertTrue(categories("the lamp is blue").isEmpty())
    }

    @Test
    fun aDisguisedSpellingMatches() {
        listOf("purp1e elephant", "purple e1eph4nt", "purpIe eIephant", "PURPLE ELEPH@NT!!").forEach { text ->
            assertTrue(text, matches(text))
        }

        assertTrue(matches("puuuuurple elephant"))
        assertTrue(matches("pppurple ellllephant"))
        assertTrue(matches("k1w1"))
        assertTrue("a double letter, stretched", "profanity" in categories("fiddddle"))
    }

    @Test
    fun lostAndAddedSpacesMatchOnlyWhatIsLong() {
        assertTrue(matches("purpleelephant"))
        assertTrue(matches("pur ple ele phant"))
        assertTrue("spelled out", matches("k i w i"))
        assertFalse("two letters aren't spelled out", "bullying" in categories("o x"))
        assertFalse(matches("ki wi"))
        assertFalse("four letters joined", "bullying" in categories("boat"))
        assertFalse("split elsewhere", "bullying" in categories("b oat"))
        assertFalse("too short to fold", "bullying" in categories("r3d"))
        assertTrue("bullying" in categories("red"))
    }

    @Test
    fun anExceptionCancelsOnlyWhatLiesInIt() {
        assertFalse(matches("a kiwi bird"))
        assertTrue(matches("a kiwi bird and a kiwi"))
    }

    @Test
    fun aTextHasEveryCategoryItMatches() {
        assertEquals(setOf("violence", "drugs", "profanity"), categories("fiddle the blue lamp, kiwi"))
        assertTrue("mild flags nothing", categories("fudge").isEmpty())
    }

    @Test
    fun theSwearingIsLeftOutForTheAbuseModel() {
        assertEquals("you are nice", list.match("You FIDDLE are fudge nice").clean)
        assertEquals("as it was when there is none", "You are NICE, kiwi!", list.match("You are NICE, kiwi!").clean)
        assertEquals("", list.match("fiddle").clean)
    }

    @Test
    fun onlyAListTheAppCanMatchIsTaken() {
        listOf("", "except\tone\n", "other\tone\n", "drugs\tOne\n", "drugs\n", "drugs\tone\ttwo\n", "drugs\tone\nother\ttwo\n").forEach { text ->
            assertThrows(text, IllegalArgumentException::class.java) { WordList.parse(text) }
        }
    }
}

class TextBlocksTest {

    private fun line(text: String, left: Int, top: Int, width: Int = 200, height: Int = 40) =
        ReadLine(text, left, top, left + width, top + height, 1f)

    private fun blocks(vararg lines: ReadLine): List<String> = TextBlocks(lines.toList()).texts

    @Test
    fun theLinesOfABubbleAreOneText() {
        assertEquals(listOf("one two three"), blocks(line("three", 0, 100), line("one", 0, 0), line("two", 0, 50)))
    }

    @Test
    fun bubblesApartOrBesideEachOtherOrOfAnotherSizeAreNot() {
        assertEquals(listOf("one", "two"), blocks(line("one", 0, 0), line("two", 0, 70)))
        assertEquals(listOf("one", "two"), blocks(line("one", 0, 0), line("two", 400, 45)))
        assertEquals(listOf("one", "two"), blocks(line("one", 0, 0), line("two", 0, 45, height = 90)))
    }

    @Test
    fun theLastLineSaysHowFarTheNextMayBe() {
        assertEquals(listOf("one two three four"), blocks(line("one", 0, 0), line("two", 0, 60), line("three", 0, 120), line("four", 0, 180)))
    }

    @Test
    fun thePiecesOfARowAreOneLine() {
        assertEquals(listOf("one two"), blocks(line("two", 240, 5), line("one", 0, 0)))
        assertEquals(listOf("one", "two"), blocks(line("one", 0, 0), line("two", 270, 0)))
        assertTrue(blocks().isEmpty())
    }
}

class WordJudgeTest {

    private val list = WordList.parse("violence\tkiwi\ndrugs\tblue lamp\nprofanity\tfiddle\n")

    private fun judge(off: Set<String> = emptySet(), abuse: ((String) -> Float)? = { 0f }) = WordJudge(list, abuse, off)

    private fun lines(vararg texts: String): List<ReadLine> =
        texts.mapIndexed { at, text -> ReadLine(text, 0, at * 200, 300, at * 200 + 40, 1f) }

    @Test
    fun itCarriesAllTheWordsAndMarksTheFlaggedOnes() {
        val words = checkNotNull(judge().of(lines("hello", "blue lamp", "a kiwi")))

        assertEquals("hello\nblue lamp\na kiwi", words.text)
        assertEquals("the most serious first", listOf("a kiwi", "blue lamp"), words.flagged)
        assertEquals(setOf("violence", "drugs"), words.categories)
    }

    @Test
    fun wordsBrokenAcrossLinesAreJoined() {
        val broken = listOf(ReadLine("the blue", 0, 0, 300, 40, 1f), ReadLine("lamp", 0, 45, 300, 85, 1f))

        assertEquals(setOf("drugs"), judge().of(broken)?.categories)
    }

    @Test
    fun theAbuseModelReadsWhatIsLeftWithoutTheSwearing() {
        val read = mutableListOf<String>()

        judge(abuse = { read.add(it); 0f }).of(lines("so FIDDLE good", "Fine", "fiddle", "123"))

        assertEquals(listOf("so good", "Fine"), read)
    }

    @Test
    fun abuseIsBullyingFromItsThreshold() {
        assertEquals(0.9f, TextJudge.ABUSE)
        assertEquals(setOf("bullying"), judge(abuse = { 0.9f }).of(lines("hello"))?.categories)
        assertEquals(emptySet<String>(), judge(abuse = { 0.899f }).of(lines("hello"))?.categories)
        assertEquals("without the model the list still judges", setOf("violence"), judge(abuse = null).of(lines("kiwi"))?.categories)
    }

    @Test
    fun whatAParentTurnedOffFlagsNothing() {
        val words = checkNotNull(judge(setOf("drugs", "bullying"), { 1f }).of(lines("blue lamp", "kiwi")))

        assertEquals(listOf("kiwi"), words.flagged)
        assertEquals(setOf("violence"), words.categories)
    }

    @Test
    fun noWordsAreNothing() {
        assertNull(judge().of(emptyList()))
    }

    @Test
    fun itNeverCarriesMoreThanTheBoxTakes() {
        val words = checkNotNull(judge().of(lines(*Array(40) { "kiwi ${"x".repeat(600)} $it" })))

        assertEquals(PictureWords.MAX_TEXT, words.text.length)
        assertEquals(PictureWords.MAX_FLAGGED, words.flagged.size)
        assertTrue(words.flagged.all { it.length == PictureWords.MAX_LINE })
        assertEquals(listOf(2_000, 20, 512), listOf(PictureWords.MAX_TEXT, PictureWords.MAX_FLAGGED, PictureWords.MAX_LINE))
    }
}

class TextTilesTest {

    @Test
    fun aPictureIsScaledToAReadableSizeNeverUp() {
        assertEquals(1f, TextTiles.scale(1_080, 2_340))
        assertEquals(1f, TextTiles.scale(300, 200))
        assertEquals(0.5f, TextTiles.scale(4_000, 2_160))
        assertTrue(TextTiles.scale(1_080, 40_000).let { 1_080 * it * 40_000 * it <= TextTiles.MAX_PIXELS * 1.001 })
    }

    @Test
    fun theTilesCoverThePictureAndOverlap() {
        listOf(1 to 1, 1_080 to 2_340, 1_088 to 1_088, 1_089 to 1_089, 1_080 to 9_000, 5_000 to 1_080).forEach { (width, height) ->
            val tiles = TextTiles(width, height).tiles()

            listOf(tiles.map { it.top to it.bottom } to height, tiles.map { it.left to it.right } to width).forEach { (all, length) ->
                val spans = all.distinct().sortedBy { it.first }

                assertEquals(0, spans.first().first)
                assertEquals(length, spans.last().second)
                assertTrue(spans.all { (from, to) -> to - from <= TextTiles.SIDE && to > from })
                assertTrue(spans.zipWithNext().all { (one, next) -> one.second - next.first >= TextTiles.OVERLAP })
            }
        }

        assertEquals(1, TextTiles(1_080, 1_088).tiles().size)
        assertEquals(3, TextTiles(1_080, 2_340).tiles().size)
    }

    @Test
    fun aBoxAtAnInnerEdgeIsCutOneAtThePicturesEdgeIsnt() {
        val tiles = TextTiles(1_080, 2_340)
        val (first, middle) = tiles.tiles()
        val last = tiles.tiles().last()

        fun box(top: Int, bottom: Int, left: Int = 0, right: Int = 1_080) = TextBoxFinder.Box(left, top, right, bottom, 1f)

        assertFalse(tiles.cut(box(0, 40), first))
        assertTrue(tiles.cut(box(1_050, 1_088), first))
        assertTrue(tiles.cut(box(0, 40), middle))
        assertFalse(tiles.cut(box(500, 540), middle))
        assertFalse(tiles.cut(box(1_050, 1_088), last))
    }

    @Test
    fun aBoxFoundTwiceIsKeptOnceTheWholeOne() {
        val whole = TextBoxFinder.Box(0, 100, 500, 140, 0.5f)
        val cut = TextBoxFinder.Box(0, 100, 600, 139, 0.9f)
        val small = TextBoxFinder.Box(0, 102, 200, 138, 0.9f)
        val other = TextBoxFinder.Box(0, 145, 500, 185, 0.9f)

        val merged = TextBoxes.merged(
            listOf(TextBoxes.Found(cut, true), TextBoxes.Found(small, false), TextBoxes.Found(whole, false), TextBoxes.Found(other, false)),
        )

        assertEquals(2, merged.size)
        assertSame(whole, merged.first { it.top == 100 })
        assertTrue(other in merged)
    }

    @Test
    fun boxesApartBothWaysAreTwo() {
        val corners = listOf(TextBoxFinder.Box(0, 0, 10, 10, 1f), TextBoxFinder.Box(500, 500, 510, 510, 1f))

        assertEquals(2, TextBoxes.merged(corners.map { TextBoxes.Found(it, false) }).size)
    }

    @Test
    fun aCutBoxIsKeptWhenNothingWholeHasIt() {
        assertEquals(1, TextBoxes.merged(listOf(TextBoxes.Found(TextBoxFinder.Box(0, 0, 9, 9, 1f), true))).size)
        assertThrows(IllegalArgumentException::class.java) { TextTiles(0, 5) }
    }
}
