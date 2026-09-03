import Darwin
import Foundation

public enum WorkerProtocolError: Error, LocalizedError, Sendable {
    case invalidFrame(String)
    case emptyText
    case batchLimit
    case frameTooLarge
    case duplicateRequestID

    public var errorDescription: String? {
        switch self {
        case .invalidFrame(let message): message
        case .emptyText: "text embedding requires non-whitespace text or text.extract/document.ocr evidence"
        case .batchLimit: "batch item count exceeds worker limit 4"
        case .frameTooLarge: "JSONL frame exceeds worker byte limit"
        case .duplicateRequestID: "batch contains duplicate request IDs"
        }
    }
}

public struct WorkerRequest: Decodable, Sendable {
    public let requestID: String
    public let task: String?
    public let text: String?
    public let evidenceInputs: [EvidenceInput]?

    enum CodingKeys: String, CodingKey {
        case requestID = "request_id"
        case task, text
        case evidenceInputs = "evidence_inputs"
    }

    public struct EvidenceInput: Decodable, Sendable {
        let kind: String?
        let payload: [String: JSONValue]?
    }

    public func preparedText(queryPrefix: String, maxCharacters: Int = 100_000) throws -> (text: String, task: String, characterTruncated: Bool) {
        let selected: String?
        if let evidenceInputs {
            selected = evidenceInputs.first { input in
                guard input.kind == "text.extract" || input.kind == "document.ocr",
                      case let .string(value)? = input.payload?["text"] else { return false }
                return !trimPythonWhitespace(value).isEmpty
            }.flatMap { input in
                guard case let .string(value)? = input.payload?["text"] else { return nil }
                return value
            }
        } else {
            selected = nil
        }
        let source = trimPythonWhitespace(selected ?? text ?? "")
        guard !source.isEmpty else { throw WorkerProtocolError.emptyText }
        let clippedScalars = source.unicodeScalars.prefix(maxCharacters)
        let characterTruncated = source.unicodeScalars.count > maxCharacters
        let clipped = String(String.UnicodeScalarView(clippedScalars))
        let resolvedTask = task ?? "search_document"
        guard resolvedTask == "search_document" || resolvedTask == "search_query" else {
            throw WorkerProtocolError.invalidFrame("unsupported embedding task: \(resolvedTask)")
        }
        return ((resolvedTask == "search_query" ? queryPrefix : "") + clipped, resolvedTask, characterTruncated)
    }
}

public enum JSONValue: Decodable, Sendable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null }
        else if let value = try? container.decode(String.self) { self = .string(value) }
        else if let value = try? container.decode(Bool.self) { self = .bool(value) }
        else if let value = try? container.decode(Double.self) { self = .number(value) }
        else if let value = try? container.decode([String: JSONValue].self) { self = .object(value) }
        else { self = .array(try container.decode([JSONValue].self)) }
    }
}

public struct WorkerBatchFrame: Decodable, Sendable {
    public let schemaVersion: Int
    public let type: String
    public let batchID: String?
    public let requests: [WorkerRequest]?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case type
        case batchID = "batch_id"
        case requests
    }

    /// Reject malformed inbound work before preparing text or allocating model
    /// inputs. The supervisor treats a request id as the result key, so a
    /// duplicate would make a bounded batch ambiguous.
    public func validatedRequests(maximumItems: Int = 4) throws -> [WorkerRequest] {
        guard schemaVersion == 1 else {
            throw WorkerProtocolError.invalidFrame("unsupported worker frame schema")
        }
        if type == "shutdown" {
            guard batchID == nil && requests == nil else {
                throw WorkerProtocolError.invalidFrame("shutdown frame must not carry a batch")
            }
            return []
        }
        guard type == "batch", let batchID, !batchID.isEmpty,
              let requests, !requests.isEmpty, requests.count <= maximumItems else {
            throw WorkerProtocolError.batchLimit
        }
        var seen: Set<String> = []
        for request in requests {
            guard !request.requestID.isEmpty else {
                throw WorkerProtocolError.invalidFrame("request_id must not be empty")
            }
            guard seen.insert(request.requestID).inserted else {
                throw WorkerProtocolError.duplicateRequestID
            }
        }
        return requests
    }
}

public func trimPythonWhitespace(_ value: String) -> String {
    guard let first = value.firstIndex(where: { !$0.isWhitespace }),
          let last = value.lastIndex(where: { !$0.isWhitespace }) else { return "" }
    return String(value[first...last])
}

public func peakResidentBytes() -> Int64 {
    var info = task_vm_info_data_t()
    var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let status = withUnsafeMutablePointer(to: &info) {
        $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
            task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
        }
    }
    return status == KERN_SUCCESS ? Int64(info.phys_footprint) : 0
}
