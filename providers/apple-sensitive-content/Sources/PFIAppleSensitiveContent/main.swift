import Foundation
import SensitiveContentAnalysis

private struct Request: Decodable {
    let absolutePath: String
    let kind: String

    enum CodingKeys: String, CodingKey {
        case absolutePath = "absolute_path"
        case kind
    }
}

private struct Response: Encodable {
    let schemaVersion = 1
    let status = "completed"
    let model = "SCSensitivityAnalyzer"
    let version = "macOS-system-model"
    let payload: Payload
    let privacy = Privacy()

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case status, model, version, payload, privacy
    }
}

private struct Payload: Encodable {
    let decision: String
    let analysisAvailable: Bool
    let policy: String

    enum CodingKeys: String, CodingKey {
        case decision
        case analysisAvailable = "analysis_available"
        case policy
    }
}

private struct Privacy: Encodable {
    let scope = "local"
    let bytesUploaded = 0

    enum CodingKeys: String, CodingKey {
        case scope
        case bytesUploaded = "bytes_uploaded"
    }
}

@main
private struct Main {
    static func main() async {
        do {
            let input = FileHandle.standardInput.readDataToEndOfFile()
            let request = try JSONDecoder().decode(Request.self, from: input)
            guard request.kind == "classification.sensitive.apple" else {
                throw NSError(domain: "PFIAppleSensitiveContent", code: 1, userInfo: [
                    NSLocalizedDescriptionKey: "unsupported evidence kind: \(request.kind)"
                ])
            }
            let analyzer = SCSensitivityAnalyzer()
            let policy: String
            switch analyzer.analysisPolicy {
            case .disabled: policy = "disabled"
            case .simpleInterventions: policy = "simple-interventions"
            case .descriptiveInterventions: policy = "descriptive-interventions"
            @unknown default: policy = "unknown"
            }
            let payload: Payload
            if analyzer.analysisPolicy == .disabled {
                payload = Payload(decision: "ambiguous", analysisAvailable: false, policy: policy)
            } else {
                let result = try await analyzer.analyzeImage(at: URL(fileURLWithPath: request.absolutePath))
                payload = Payload(
                    decision: result.isSensitive ? "unsafe" : "safe",
                    analysisAvailable: true, policy: policy
                )
            }
            FileHandle.standardOutput.write(try JSONEncoder().encode(Response(payload: payload)))
        } catch {
            FileHandle.standardError.write(Data("apple-sensitive-content: \(error)\n".utf8))
            exit(1)
        }
    }
}
