package com.aether.sdk

import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ConsentGrantsTest {
    @Test
    fun `restore grant revoke and reset preserve previously captured snapshots`() {
        val saved = mutableSetOf("analytics")
        var persisted: Set<String>? = null
        val grants = ConsentGrants { persisted = it }
        grants.restore { saved }
        val before = grants.snapshot
        saved.clear()
        grants.grant(listOf("commerce", "commerce"))
        val captured = grants.snapshot
        grants.revoke(listOf("analytics"))
        assertEquals(setOf("commerce"), persisted)
        grants.clear()
        assertNull(persisted)
        assertEquals(emptySet<String>(), grants.snapshot)
        assertEquals(setOf("analytics"), before)
        assertEquals(setOf("analytics", "commerce"), captured)
    }

    @Test
    fun `concurrent grants and revocations preserve independent changes and persistence order`() {
        var persisted: Set<String>? = null
        val grants = ConsentGrants { persisted = it }
        val workers = Executors.newFixedThreadPool(5)
        val start = CountDownLatch(1)
        try {
            val writes = (1..4).map { id ->
                workers.submit {
                    start.await()
                    repeat(500) {
                        grants.grant(listOf("grant-$id", "temporary-$id"))
                        grants.revoke(listOf("temporary-$id"))
                    }
                }
            }
            val reads = workers.submit {
                start.await()
                repeat(2000) {
                    val snapshot = grants.snapshot
                    assertEquals(snapshot.size, snapshot.toList().size)
                }
            }
            start.countDown()
            (writes + reads).forEach { it.get(10, TimeUnit.SECONDS) }
            assertEquals((1..4).map { "grant-$it" }.toSet(), grants.snapshot)
            assertEquals(grants.snapshot, persisted)
        } finally {
            workers.shutdownNow()
        }
    }
}
