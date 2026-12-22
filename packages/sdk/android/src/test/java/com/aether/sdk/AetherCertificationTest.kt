package com.aether.sdk

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

/**
 * U5 certification: the Android SDK's public calls emit the same canonical
 * event types and properties as every other SDK for the shared script in
 * packages/shared/contracts/sdk-certification-v1.json. Identify needs
 * Context-backed storage, so it is certified by the server acceptance test
 * (services/api/tests/unit/test_sdk_certification.py) instead.
 */
class AetherCertificationTest {

    @After
    fun clearSink() {
        Aether.certificationSink = null
    }

    @Test
    fun `public calls emit the shared certification events`() {
        val vector = JSONObject(File(findRepositoryRoot(), "packages/shared/contracts/sdk-certification-v1.json").readText())
        val steps = vector.getJSONArray("steps")
        val emitted = mutableListOf<Pair<String, Map<String, Any?>>>()
        Aether.certificationSink = { type, properties -> emitted += type to properties }

        var expectedCount = 0
        for (index in 0 until steps.length()) {
            val step = steps.getJSONObject(index)
            val args = step.getJSONObject("args")
            when (step.getString("call")) {
                "identify" -> continue
                "screen" -> Aether.screenView(args.getString("name"))
                "productView" -> Aether.trackProductView(args.getJSONObject("product").toMap().mapValues { it.value!! })
                "addToCart" -> Aether.trackAddToCart(args.getJSONObject("item").toMap().mapValues { it.value!! })
                "purchase" -> Aether.trackPurchase(args.getString("orderId"), args.getDouble("total"), args.getString("currency"))
                else -> error("unknown certification call ${step.getString("call")}")
            }
            expectedCount++
            val expected = step.getJSONObject("expected")
            val (type, properties) = emitted.last()
            assertEquals("type for ${step.getString("call")}", expected.getString("type"), type)
            val expectedProperties = expected.getJSONObject("properties")
            for (key in expectedProperties.keys()) {
                assertEquals(
                    "${step.getString("call")}.$key",
                    normalize(expectedProperties.get(key)),
                    normalize(properties[key]),
                )
            }
        }
        assertEquals(expectedCount, emitted.size)
    }

    private fun normalize(value: Any?): Any? = when (value) {
        is Number -> value.toDouble()
        else -> value
    }

    private fun JSONObject.toMap(): Map<String, Any?> = keys().asSequence().associateWith { get(it) }

    private fun findRepositoryRoot(): File {
        var directory = File(System.getProperty("user.dir")).absoluteFile
        while (true) {
            if (File(directory, "packages/shared/contracts/sdk-certification-v1.json").isFile) return directory
            directory = directory.parentFile ?: break
        }
        error("Shared certification vector not found from ${System.getProperty("user.dir")}")
    }
}
