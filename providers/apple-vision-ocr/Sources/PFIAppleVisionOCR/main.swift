import Foundation
import Vision

private struct ProviderRequest: Decodable {
    let absolutePath: String
    let kind: String

    enum CodingKeys: String, CodingKey {
        case absolutePath = "absolute_path"
        case kind
    }
}

private struct ProviderResponse: Encodable {
    let schemaVersion = 1
    let status: String
    let confidence: Double
    let model: String
    let version: String
    let payload: OCRPayload
    let privacy: Privacy

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case status, confidence, model, version, payload, privacy
    }
}

private struct OCRPayload: Encodable {
    let text: String
    let characterCount: Int
    let engine: String
    let documents: [DocumentPayload]

    enum CodingKeys: String, CodingKey {
        case text
        case characterCount = "character_count"
        case engine
        case documents
    }
}

private struct DocumentPayload: Encodable {
    let title: String?
    let text: String
    let paragraphs: [String]
    let tables: [[[String]]]
    let lists: [[String]]
    let confidence: Double
}

private struct Privacy: Encodable {
    let scope = "local"
    let bytesUploaded = 0

    enum CodingKeys: String, CodingKey {
        case scope
        case bytesUploaded = "bytes_uploaded"
    }
}

private enum ProviderFailure: Error, CustomStringConvertible {
    case invalidKind(String)
    case noInput
    case noRecognizedText

    var description: String {
        switch self {
        case .invalidKind(let kind): "unsupported evidence kind: \(kind)"
        case .noInput: "expected one JSON request on standard input"
        case .noRecognizedText: "Vision did not recognize text"
        }
    }
}

@available(macOS 26.0, *)
private func recognizeStructured(url: URL) async throws -> (OCRPayload, Double) {
    var request = RecognizeDocumentsRequest()
    request.textRecognitionOptions.automaticallyDetectLanguage = true
    request.textRecognitionOptions.useLanguageCorrection = true
    let observations = try await request.perform(on: url)
    guard !observations.isEmpty else { throw ProviderFailure.noRecognizedText }

    var recognitionConfidences: [Double] = []
    let documents = observations.map { observation in
        let document = observation.document
        let lineConfidences = document.text.lines.compactMap {
            $0.topCandidates(1).first.map { Double($0.confidence) }
        }
        recognitionConfidences.append(contentsOf: lineConfidences)
        let confidence = lineConfidences.isEmpty
            ? Double(observation.confidence)
            : lineConfidences.reduce(0, +) / Double(lineConfidences.count)
        return DocumentPayload(
            title: document.title?.transcript,
            text: document.text.transcript,
            paragraphs: document.paragraphs.map(\.transcript),
            tables: document.tables.map { table in
                table.rows.map { row in row.map { $0.content.text.transcript } }
            },
            lists: document.lists.map { list in list.items.map(\.itemString) },
            confidence: confidence
        )
    }
    let text = documents.map(\.text).joined(separator: "\n\n")
    let confidence = recognitionConfidences.isEmpty
        ? documents.map(\.confidence).reduce(0, +) / Double(documents.count)
        : recognitionConfidences.reduce(0, +) / Double(recognitionConfidences.count)
    return (
        OCRPayload(
            text: text, characterCount: text.count, engine: "RecognizeDocumentsRequest",
            documents: documents
        ),
        confidence
    )
}

private func recognizeLegacy(url: URL) throws -> (OCRPayload, Double) {
    var recognized: [(String, Double)] = []
    let request = VNRecognizeTextRequest { request, error in
        guard error == nil, let observations = request.results as? [VNRecognizedTextObservation] else {
            return
        }
        recognized = observations.compactMap { observation in
            observation.topCandidates(1).first.map { ($0.string, Double($0.confidence)) }
        }
    }
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.automaticallyDetectsLanguage = true
    try VNImageRequestHandler(url: url).perform([request])
    guard !recognized.isEmpty else { throw ProviderFailure.noRecognizedText }
    let text = recognized.map(\.0).joined(separator: "\n")
    let confidence = recognized.map(\.1).reduce(0, +) / Double(recognized.count)
    return (
        OCRPayload(
            text: text, characterCount: text.count, engine: "VNRecognizeTextRequest",
            documents: [
                DocumentPayload(
                    title: nil, text: text, paragraphs: recognized.map(\.0), tables: [],
                    lists: [], confidence: confidence
                )
            ]
        ),
        confidence
    )
}

@main
private struct Main {
    static func main() async {
        do {
            let input = FileHandle.standardInput.readDataToEndOfFile()
            guard !input.isEmpty else { throw ProviderFailure.noInput }
            let request = try JSONDecoder().decode(ProviderRequest.self, from: input)
            guard request.kind == "document.ocr" else {
                throw ProviderFailure.invalidKind(request.kind)
            }
            let url = URL(fileURLWithPath: request.absolutePath)
            let result: (OCRPayload, Double)
            if #available(macOS 26.0, *) {
                result = try await recognizeStructured(url: url)
            } else {
                result = try recognizeLegacy(url: url)
            }
            let response = ProviderResponse(
                status: "completed", confidence: result.1, model: result.0.engine,
                version: "1", payload: result.0, privacy: Privacy()
            )
            let output = try JSONEncoder().encode(response)
            FileHandle.standardOutput.write(output)
        } catch {
            let message = Data("apple-vision-ocr: \(error)\n".utf8)
            FileHandle.standardError.write(message)
            exit(1)
        }
    }
}
