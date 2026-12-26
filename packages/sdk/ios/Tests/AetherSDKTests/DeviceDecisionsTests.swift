import XCTest
@testable import AetherSDK

final class DeviceDecisionsTests: XCTestCase {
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
        let ack = Data(#"{"data":{"authoritative_receipt_ids":["id"]}}"#.utf8)
        XCTAssertTrue(restored.acknowledge(grant, response: ack))
        let revoke = try XCTUnwrap(restored.first)
        let body = try JSONSerialization.jsonObject(with: revoke) as? [String: Any]
        XCTAssertEqual(body?["granted"] as? Bool, false)
        XCTAssertEqual(body?["anonymous_id"] as? String, "device")
        XCTAssertTrue(restored.acknowledge(revoke, response: ack))
        XCTAssertNil(restored.first)
    }
}
