package com.aether.sdk

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class DeviceDecisionsTest {
    @Test fun replayAfterRestartPreservesOrderAndDevice() = runBlocking {
        var saved: String? = null
        val queue = DeviceDecisions(null) { saved = it }
        queue.record("first", listOf("analytics"), true)
        queue.record("first", listOf("analytics"), false)
        var original: String? = null
        assertFalse(queue.sync {
            original = it.getString("snapshot_id")
            JSONObject()
        })
        val restarted = DeviceDecisions(saved) { saved = it }
        val sent = mutableListOf<JSONObject>()
        assertTrue(restarted.sync {
            sent.add(it)
            JSONObject("""{"data":{"authoritative_receipt_ids":["id"]}}""")
        })
        assertEquals(original, sent.first().getString("snapshot_id"))
        assertEquals(listOf(true, false), sent.map { it.getBoolean("granted") })
        assertTrue(sent.all { it.getString("anonymous_id") == "first" && !it.has("user_id") })
        assertNull(saved)
    }
}
