import Foundation

/// Persist the original device, time and decision ID across retries and identity resets.
final class DeviceDecisions {
    private let defaults: UserDefaults
    private let key: String
    private let lock = NSLock()
    private var pending: [Data]
    private var counters: [String: Int] = [:]

    var withdrawals: [String: Int] {
        lock.lock()
        defer { lock.unlock() }
        return counters
    }

    init(defaults: UserDefaults, key: String) {
        self.defaults = defaults
        self.key = key
        self.pending = defaults.array(forKey: key) as? [Data] ?? []
    }

    func record(anonymousId: String, purposes: [String], granted: Bool) {
        guard !anonymousId.isEmpty, !purposes.isEmpty else { return }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let choice: [String: Any] = [
            "anonymous_id": anonymousId, "purposes": Array(Set(purposes)).sorted(),
            "granted": granted, "source": "ios_sdk", "mode": "opt_in",
            "sdk_decision_at": formatter.string(from: Date()),
            "snapshot_id": UUID().uuidString
        ]
        guard let body = try? JSONSerialization.data(withJSONObject: choice) else { return }
        lock.lock()
        defer { lock.unlock() }
        if !granted {
            for purpose in Set(purposes) { counters[purpose, default: 0] += 1 }
        }
        pending.append(body)
        defaults.set(pending, forKey: key)
    }

    var first: Data? {
        lock.lock()
        defer { lock.unlock() }
        return pending.first
    }

    func acknowledge(_ decision: Data, response: Data) -> Bool {
        guard let json = try? JSONSerialization.jsonObject(with: response) as? [String: Any],
              let data = json["data"] as? [String: Any],
              let ids = data["authoritative_receipt_ids"] as? [String],
              !ids.isEmpty, ids.allSatisfy({ !$0.isEmpty }) else { return false }
        lock.lock()
        defer { lock.unlock() }
        guard pending.first == decision else { return false }
        pending.removeFirst()
        defaults.set(pending, forKey: key)
        return true
    }
}
