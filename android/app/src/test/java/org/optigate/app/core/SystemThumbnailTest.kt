package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Android's own thumbnails of indexed items (internal #534, Test-S23 2026-11-28): recognised by path, confirmed by the index. */
class SystemThumbnailTest {

    @Test
    fun aThumbnailNamesTheItemItCopies() {
        assertEquals(setOf("images:1000002346", "video:1000002346"), SystemThumbnail("Pictures/.thumbnails/1000002346.jpg").keys)
        assertEquals(setOf("images:42", "video:42"), SystemThumbnail("DCIM/.thumbnails/42.JPG").keys)
    }

    @Test
    fun anyOtherFileIsNoThumbnail() {
        assertTrue(SystemThumbnail("Pictures/.thumbnails/beach.jpg").keys.isEmpty())
        assertTrue(SystemThumbnail("Pictures/.hidden/1000002346.jpg").keys.isEmpty())
        assertTrue(SystemThumbnail("Pictures/.thumbnails/sub/1000002346.jpg").keys.isEmpty())
        assertTrue(SystemThumbnail("Pictures/.thumbnails/1000002346.mp4").keys.isEmpty())
        assertTrue(SystemThumbnail("1000002346.jpg").keys.isEmpty())
    }
}
