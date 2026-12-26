import XCTest
@testable import AetherSDK

final class DeviceDecisionsTests: XCTestCase {
    private func response(for decision: Data, ids: [String], purposes: [String]? = nil) throws -> Data {
        let choice = try XCTUnwrap(JSONSerialization.jsonObject(with: decision) as? [String: Any])
        let requested = try XCTUnwrap(choice["purposes"] as? [String])
        let data: [String: Any] = [
            "snapshot_id": try XCTUnwrap(choice["snapshot_id"] as? String),
            "purposes": purposes ?? requested,
            "authoritative_receipt_ids": ids
        ]
        return try JSONSerialization.data(withJSONObject: ["data": data])
    }

    func testMultiPurposeDecisionRequiresCompleteReceipts() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let queue = DeviceDecisions(defaults: defaults, key: "site")
        queue.record(anonymousId: "device", purposes: ["analytics", "commerce", "analytics"], granted: false)
        let choice = try XCTUnwrap(queue.first)
        for ids in [["a"], ["a", "a"], ["a", " "], ["a", "b", "c"]] {
            let partial = try response(for: choice, ids: ids)
            XCTAssertFalse(queue.acknowledge(choice, response: partial))
        }
        let wrong = try response(for: choice, ids: ["a", "b"], purposes: ["analytics", "marketing"])
        XCTAssertFalse(queue.acknowledge(choice, response: wrong))
        let restored = DeviceDecisions(defaults: defaults, key: "site")
        XCTAssertEqual(restored.first, choice)
        let complete = try response(for: choice, ids: ["a", "b"], purposes: ["commerce", "analytics"])
        XCTAssertTrue(restored.acknowledge(choice, response: complete))
        XCTAssertNil(restored.first)
    }

    func testWithdrawalInvalidatesSinglePurposeEventsAndRetries() {
        let snapshot = ["analytics": true]
        XCTAssertTrue(Aether.allowedByConsent(.track, captured: snapshot, grants: ["analytics"]))
        XCTAssertFalse(Aether.allowedByConsent(.track, captured: snapshot, grants: []))
        XCTAssertFalse(Aether.allowedByConsent(.track, captured: snapshot, grants: ["analytics"],
                                              before: [:], current: ["analytics": 1]))
        XCTAssertTrue(Aether.allowedByConsent(.consent, captured: nil, grants: []))
    }

    func testRestartAndReceiptOrder() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let queue = DeviceDecisions(defaults: defaults, key: "siteA")
        queue.record(anonymousId: "device", purposes: ["analytics"], granted: true)
        queue.record(anonymousId: "device", purposes: ["analytics"], granted: false)
        let grant = try XCTUnwrap(queue.first)
        XCTAssertFalse(queue.acknowledge(grant, response: Data("{}".utf8)))
        let restored = DeviceDecisions(defaults: defaults, key: "siteA")
        XCTAssertEqual(restored.first, grant)
        XCTAssertNil(DeviceDecisions(defaults: defaults, key: "siteB").first)
        let ack = try response(for: grant, ids: ["grant"])
        XCTAssertTrue(restored.acknowledge(grant, response: ack))
        let revoke = try XCTUnwrap(restored.first)
        let body = try JSONSerialization.jsonObject(with: revoke) as? [String: Any]
        XCTAssertEqual(body?["granted"] as? Bool, false)
        XCTAssertEqual(body?["anonymous_id"] as? String, "device")
        XCTAssertFalse(restored.acknowledge(revoke, response: ack))
        XCTAssertEqual(restored.first, revoke)
        let revokeAck = try response(for: revoke, ids: ["withdrawal"])
        XCTAssertTrue(restored.acknowledge(revoke, response: revokeAck))
        XCTAssertNil(restored.first)
    }
}
