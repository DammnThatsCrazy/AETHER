import XCTest
@testable import AetherSDK

/// U5 certification: the iOS SDK's public calls emit the same canonical event
/// types and properties as every other SDK for the shared script in
/// packages/shared/contracts/sdk-certification-v1.json. Identify needs
/// persisted identity state, so it is certified by the server acceptance test
/// (services/api/tests/unit/test_sdk_certification.py) instead.
final class AetherCertificationTests: XCTestCase {
    override func tearDown() {
        Aether.shared.certificationSink = nil
        super.tearDown()
    }

    func testPublicCallsEmitTheSharedCertificationEvents() throws {
        let vector = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: try certificationVectorURL())) as? [String: Any]
        )
        let steps = try XCTUnwrap(vector["steps"] as? [[String: Any]])
        var emitted: [(String, [String: AnyCodable])] = []
        Aether.shared.certificationSink = { type, properties in emitted.append((type.rawValue, properties)) }

        var expectedCount = 0
        for step in steps {
            let call = try XCTUnwrap(step["call"] as? String)
            let args = try XCTUnwrap(step["args"] as? [String: Any])
            switch call {
            case "identify":
                continue
            case "screen":
                Aether.shared.screenView(try XCTUnwrap(args["name"] as? String))
            case "productView":
                Aether.shared.trackProductView(codable(try XCTUnwrap(args["product"] as? [String: Any])))
            case "addToCart":
                Aether.shared.trackAddToCart(codable(try XCTUnwrap(args["item"] as? [String: Any])))
            case "purchase":
                Aether.shared.trackPurchase(
                    orderId: try XCTUnwrap(args["orderId"] as? String),
                    total: try XCTUnwrap((args["total"] as? NSNumber)?.doubleValue),
                    currency: try XCTUnwrap(args["currency"] as? String)
                )
            default:
                XCTFail("unknown certification call \(call)")
            }
            expectedCount += 1
            let expected = try XCTUnwrap(step["expected"] as? [String: Any])
            let (type, properties) = try XCTUnwrap(emitted.last)
            XCTAssertEqual(type, expected["type"] as? String, "type for \(call)")
            let expectedProperties = try XCTUnwrap(expected["properties"] as? [String: Any])
            for (key, value) in expectedProperties {
                XCTAssertEqual(normalize(properties[key]?.value), normalize(value), "\(call).\(key)")
            }
        }
        XCTAssertEqual(emitted.count, expectedCount)
    }

    private func codable(_ values: [String: Any]) -> [String: AnyCodable] {
        values.mapValues { AnyCodable($0) }
    }

    private func normalize(_ value: Any?) -> String {
        switch value {
        case let number as NSNumber where !(number is Bool): return String(number.doubleValue)
        case let int as Int: return String(Double(int))
        case let double as Double: return String(double)
        case let string as String: return string
        case nil: return "<nil>"
        default: return String(describing: value!)
        }
    }

    private func certificationVectorURL() throws -> URL {
        var directory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        while directory.path != "/" {
            let candidate = directory.appendingPathComponent("packages/shared/contracts/sdk-certification-v1.json")
            if FileManager.default.fileExists(atPath: candidate.path) { return candidate }
            directory = directory.deletingLastPathComponent()
        }
        throw NSError(domain: "AetherCertificationTests", code: 1,
                      userInfo: [NSLocalizedDescriptionKey: "Shared certification vector not found"])
    }
}
