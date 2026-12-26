package com.aether.sdk

import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID

/** One ordered, install-scoped queue. Never hold the caller's lock during network IO. */
internal class DeviceDecisions(saved: String?, private val persist: (String?) -> Unit) {
    private val sender = Mutex()
    private val pending = saved?.let { JSONArray(it) } ?: JSONArray()

    @Synchronized
    fun record(anonymousId: String, purposes: List<String>, granted: Boolean) {
        if (anonymousId.isBlank() || purposes.isEmpty()) return
        val format = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.US)
        format.timeZone = TimeZone.getTimeZone("UTC")
        pending.put(JSONObject().apply {
            put("anonymous_id", anonymousId)
            put("purposes", JSONArray(purposes.distinct()))
            put("granted", granted)
            put("source", "android_sdk")
            put("mode", "opt_in")
            put("sdk_decision_at", format.format(Date()))
            put("snapshot_id", UUID.randomUUID().toString())
        })
        persist(pending.toString())
    }

    suspend fun sync(post: (JSONObject) -> JSONObject): Boolean = sender.withLock {
        while (true) {
            val decision = synchronized(this) { pending.optJSONObject(0) } ?: break
            val response = post(decision)
            val ids = response.optJSONObject("data")?.optJSONArray("authoritative_receipt_ids")
            if (ids == null || ids.length() == 0 ||
                (0 until ids.length()).any { (ids.opt(it) as? String).isNullOrBlank() }
            ) return@withLock false
            synchronized(this) {
                pending.remove(0)
                persist(if (pending.length() == 0) null else pending.toString())
            }
        }
        true
    }
}
