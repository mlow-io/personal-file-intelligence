import Foundation
import Testing
@testable import PFICoreMLBGEEmbedding

@Suite("Core ML BGE worker framing")
struct WorkerProtocolTests {
    @Test("accepts a bounded, unique batch")
    func acceptsBoundedUniqueBatch() throws {
        let frame = try decode(["schema_version": 1, "type": "batch", "batch_id": "batch-1", "requests": [
            ["request_id": "one", "text": "one"],
            ["request_id": "two", "text": "two"],
        ]])
        #expect(try frame.validatedRequests().map(\.requestID) == ["one", "two"])
    }

    @Test("rejects duplicate, empty, and oversized batches before inference")
    func rejectsInvalidBatches() throws {
        let duplicate = try decode(["schema_version": 1, "type": "batch", "batch_id": "batch", "requests": [
            ["request_id": "same", "text": "one"], ["request_id": "same", "text": "two"],
        ]])
        #expect(throws: WorkerProtocolError.self) { try duplicate.validatedRequests() }
        let emptyID = try decode(["schema_version": 1, "type": "batch", "batch_id": "batch", "requests": [
            ["request_id": "", "text": "one"],
        ]])
        #expect(throws: WorkerProtocolError.self) { try emptyID.validatedRequests() }
        let oversized = try decode(["schema_version": 1, "type": "batch", "batch_id": "batch", "requests": (0..<5).map {
            ["request_id": "\($0)", "text": "text"]
        }])
        #expect(throws: WorkerProtocolError.self) { try oversized.validatedRequests() }
    }

    @Test("shutdown cannot smuggle a batch")
    func rejectsShutdownWithWork() throws {
        let invalid = try decode(["schema_version": 1, "type": "shutdown", "requests": []])
        #expect(throws: WorkerProtocolError.self) { try invalid.validatedRequests() }
    }

    private func decode(_ object: [String: Any]) throws -> WorkerBatchFrame {
        try JSONDecoder().decode(WorkerBatchFrame.self, from: JSONSerialization.data(withJSONObject: object))
    }
}
