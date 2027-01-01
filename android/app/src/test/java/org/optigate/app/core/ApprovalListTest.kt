package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.ApprovalList.Decision

class ApprovalListTest {

    private fun answer(approved: List<String> = listOf("com.example.chat"), notApproved: List<String> = listOf("com.example.game")) =
        JSONObject()
            .put("on", true)
            .put("version", "0123456789abcdef")
            .put("approved", JSONArray(approved))
            .put("not_approved", JSONArray(notApproved))

    @Test
    fun readsTheBoxsAnswer() {
        val list = ApprovalList.from(answer())

        assertTrue(list.on)
        assertEquals("0123456789abcdef", list.version)
        assertEquals(Decision.APPROVED, list.decision("com.example.chat"))
        assertEquals(Decision.NOT_APPROVED, list.decision("com.example.game"))
        assertEquals(Decision.WAITING, list.decision("com.example.new"))
    }

    @Test
    fun survivesTheStoredCopy() {
        val copy = ApprovalList.from(ApprovalList.from(answer()).toJson())

        assertEquals(Decision.APPROVED, copy.decision("com.example.chat"))
        assertEquals(Decision.NOT_APPROVED, copy.decision("com.example.game"))
    }

    @Test
    fun readsOff() {
        val off = JSONObject()
            .put("on", false)
            .put("version", ApprovalList.OFF)
            .put("approved", JSONArray())
            .put("not_approved", JSONArray())

        assertFalse(ApprovalList.from(off).on)
    }

    @Test
    fun refusesAnAppOnBothSides() {
        assertThrows(IllegalArgumentException::class.java) {
            ApprovalList.from(answer(approved = listOf("com.example.game")))
        }
    }

    @Test
    fun readsTheVersionFromThePolicy() {
        val before = JSONObject().put("version", 3).put("remove", false)
        val after = JSONObject().put("version", 3).put("remove", false).put("apps", "abc")

        assertEquals(ApprovalList.OFF, BoxPolicy.from(before).apps)
        assertEquals("abc", BoxPolicy.from(after).apps)
    }
}
