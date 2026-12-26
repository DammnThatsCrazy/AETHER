package com.aether.sdk

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class DeviceDecisionsTest {
    @Test fun withdrawalInvalidatesQueuedAnalyticsAndRetries() {
        val event = JSONObject("""{"type":"track","anonymousId":"a","context":{"consent":{"analytics":true}}}""")
        val grants = ConsentGrants {}
        grants.grant(listOf("analytics"))
        val before = grants.withdrawals
        fun allowed(id: String) = Aether.allowedByConsent(event, id, grants.snapshot, before, grants.withdrawals)
        assertTrue(allowed("a"))
        assertFalse(allowed("b"))
        grants.revoke(listOf("analytics"))
        assertFalse(allowed("a"))
        grants.grant(listOf("analytics"))
        assertFalse(allowed("a"))
        assertTrue(Aether.allowedByConsent(event, "a", grants.snapshot, grants.withdrawals, grants.withdrawals))
    }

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
