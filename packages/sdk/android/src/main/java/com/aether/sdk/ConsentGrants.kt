package com.aether.sdk

/** Publish a fresh set on every change so queue readers can retain a stable snapshot. */
internal class ConsentGrants(private val persist: (Set<String>?) -> Unit) {
    @Volatile
    var snapshot: Set<String> = emptySet()
        private set

    // Keep a bounded counter per purpose so regrant cannot revive a retry.
    @Volatile
    var withdrawals: Map<String, Int> = emptyMap()
        private set

    @Synchronized
    fun restore(load: () -> Set<String>?) {
        snapshot = load().orEmpty().toSet()
    }

    // Serialize persistence with updates so an older write cannot undo a revocation.
    @Synchronized
    fun grant(categories: List<String>) {
        snapshot = snapshot + categories
        persist(snapshot)
    }

    @Synchronized
    fun revoke(categories: List<String>) {
        withdrawals = withdrawals + categories.associateWith { (withdrawals[it] ?: 0) + 1 }
        snapshot = snapshot - categories.toSet()
        persist(snapshot)
    }

    @Synchronized
    fun clear() {
        snapshot = emptySet()
        persist(null)
    }
}
