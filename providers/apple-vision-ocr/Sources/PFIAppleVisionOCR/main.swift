import Foundation
import Vision
import AppKit
import PDFKit

private struct ProviderRequest: Decodable {
    let absolutePath: String
    let kind: String
    let requirement: Requirement?

    enum CodingKeys: String, CodingKey {
        case absolutePath = "absolute_path"
        case kind
        case requirement
    }
}

private struct Requirement: Decodable {
    let config: OCRConfiguration?
}

private struct OCRConfiguration: Decodable {
    let maxPDFPages: Int?
    let maxPDFPagePixels: Int?
    let renderDPI: Int?
    let maxOCRCharacters: Int?

    enum CodingKeys: String, CodingKey {
        case maxPDFPages = "max_pdf_pages"
        case maxPDFPagePixels = "max_pdf_page_pixels"
        case renderDPI = "render_dpi"
        case maxOCRCharacters = "max_ocr_characters"
    }
}

private struct OCRLimits {
    let maxPDFPages: Int
    let maxPDFPagePixels: Int
    let renderDPI: Int
    let maxOCRCharacters: Int

    init(_ configuration: OCRConfiguration?) throws {
        maxPDFPages = configuration?.maxPDFPages ?? 100
        maxPDFPagePixels = configuration?.maxPDFPagePixels ?? 16_000_000
        renderDPI = configuration?.renderDPI ?? 144
        maxOCRCharacters = configuration?.maxOCRCharacters ?? 2_000_000
        guard (1...100).contains(maxPDFPages),
              (1_000_000...40_000_000).contains(maxPDFPagePixels),
              (72...300).contains(renderDPI),
              (1...2_000_000).contains(maxOCRCharacters) else {
            throw ProviderFailure.invalidLimits
        }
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
    let pages: [PagePayload]

    enum CodingKeys: String, CodingKey {
        case text
        case characterCount = "character_count"
        case engine
        case documents
        case pages
    }
}

private struct DocumentPayload: Encodable {
    let title: String?
    let text: String
    let paragraphs: [String]
    let tables: [[[String]]]
    let lists: [[String]]
    let confidence: Double
    let pageIndex: Int

    enum CodingKeys: String, CodingKey {
        case title, text, paragraphs, tables, lists, confidence
        case pageIndex = "page_index"
    }
}

private struct PagePayload: Encodable {
    let pageIndex: Int
    let characterStart: Int
    let characterEnd: Int
    let text: String
    let confidence: Double

    enum CodingKeys: String, CodingKey {
        case pageIndex = "page_index"
        case characterStart = "character_start"
        case characterEnd = "character_end"
        case text, confidence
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

private enum ProviderFailure: Error, CustomStringConvertible {
    case invalidKind(String)
    case noInput
    case noRecognizedText
    case invalidLimits
    case unreadablePDF
    case lockedPDF
    case pdfPageLimit(Int)
    case invalidPageGeometry(Int)
    case pageRenderFailure(Int)
    case OCRCharacterLimit(Int)

    var description: String {
        switch self {
        case .invalidKind(let kind): "unsupported evidence kind: \(kind)"
        case .noInput: "expected one JSON request on standard input"
        case .noRecognizedText: "Vision did not recognize text"
        case .invalidLimits: "OCR limits are outside the supported local bounds"
        case .unreadablePDF: "PDF could not be opened for local OCR"
        case .lockedPDF: "PDF is locked and cannot be rasterized for OCR"
        case .pdfPageLimit(let count): "PDF has \(count) pages above the configured OCR limit"
        case .invalidPageGeometry(let page): "PDF page \(page) has invalid geometry"
        case .pageRenderFailure(let page): "PDF page \(page) could not be rendered locally"
        case .OCRCharacterLimit(let limit): "OCR text exceeds the configured \(limit)-character limit"
        }
    }
}

@available(macOS 26.0, *)
private func recognizeStructured(url: URL, pageIndex: Int) async throws -> (OCRPayload, Double) {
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
            confidence: confidence,
            pageIndex: pageIndex
        )
    }
    let text = documents.map(\.text).joined(separator: "\n\n")
    let confidence = recognitionConfidences.isEmpty
        ? documents.map(\.confidence).reduce(0, +) / Double(documents.count)
        : recognitionConfidences.reduce(0, +) / Double(recognitionConfidences.count)
    return (
        OCRPayload(
            text: text, characterCount: text.count, engine: "RecognizeDocumentsRequest",
            documents: documents,
            pages: [
                PagePayload(
                    pageIndex: pageIndex, characterStart: 0, characterEnd: text.count,
                    text: text, confidence: confidence
                )
            ]
        ),
        confidence
    )
}

private func recognizeLegacy(url: URL, pageIndex: Int) throws -> (OCRPayload, Double) {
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
                    lists: [], confidence: confidence, pageIndex: pageIndex
                )
            ],
            pages: [
                PagePayload(
                    pageIndex: pageIndex, characterStart: 0, characterEnd: text.count,
                    text: text, confidence: confidence
                )
            ]
        ),
        confidence
    )
}

private func recognizePage(url: URL, pageIndex: Int) async throws -> (OCRPayload, Double) {
    if #available(macOS 26.0, *) {
        return try await recognizeStructured(url: url, pageIndex: pageIndex)
    }
    return try recognizeLegacy(url: url, pageIndex: pageIndex)
}

private func renderedPageData(_ page: PDFPage, pageIndex: Int, limits: OCRLimits) throws -> Data {
    let bounds = page.bounds(for: .mediaBox)
    guard bounds.width > 0, bounds.height > 0 else {
        throw ProviderFailure.invalidPageGeometry(pageIndex)
    }
    let requestedScale = CGFloat(limits.renderDPI) / 72.0
    let pixelBoundScale = sqrt(CGFloat(limits.maxPDFPagePixels) / (bounds.width * bounds.height))
    let scale = min(requestedScale, pixelBoundScale)
    let width = max(1, Int((bounds.width * scale).rounded(.up)))
    let height = max(1, Int((bounds.height * scale).rounded(.up)))
    guard width <= Int.max / height, width * height <= limits.maxPDFPagePixels else {
        throw ProviderFailure.invalidPageGeometry(pageIndex)
    }
    let image = page.thumbnail(of: NSSize(width: width, height: height), for: .mediaBox)
    guard let tiff = image.tiffRepresentation,
          let bitmap = NSBitmapImageRep(data: tiff),
          bitmap.pixelsWide > 0,
          bitmap.pixelsHigh > 0,
          bitmap.pixelsWide <= Int.max / bitmap.pixelsHigh,
          bitmap.pixelsWide * bitmap.pixelsHigh <= limits.maxPDFPagePixels,
          let png = bitmap.representation(using: .png, properties: [:]) else {
        throw ProviderFailure.pageRenderFailure(pageIndex)
    }
    return png
}

private func recognizePDF(url: URL, limits: OCRLimits) async throws -> (OCRPayload, Double) {
    guard let document = PDFDocument(url: url) else { throw ProviderFailure.unreadablePDF }
    guard !document.isLocked else { throw ProviderFailure.lockedPDF }
    guard document.pageCount > 0 else { throw ProviderFailure.noRecognizedText }
    guard document.pageCount <= limits.maxPDFPages else {
        throw ProviderFailure.pdfPageLimit(document.pageCount)
    }

    let temporaryDirectory = FileManager.default.temporaryDirectory
        .appendingPathComponent("pfi-apple-vision-ocr-\(UUID().uuidString)", isDirectory: true)
    try FileManager.default.createDirectory(
        at: temporaryDirectory, withIntermediateDirectories: true,
        attributes: [.posixPermissions: 0o700]
    )
    defer { try? FileManager.default.removeItem(at: temporaryDirectory) }

    var text = ""
    var pages: [PagePayload] = []
    var documents: [DocumentPayload] = []
    var confidences: [Double] = []
    for pageIndex in 0..<document.pageCount {
        guard let page = document.page(at: pageIndex) else {
            throw ProviderFailure.pageRenderFailure(pageIndex + 1)
        }
        let renderedPageURL = temporaryDirectory.appendingPathComponent("page-\(pageIndex + 1).png")
        do {
            try renderedPageData(page, pageIndex: pageIndex + 1, limits: limits).write(
                to: renderedPageURL, options: .atomic
            )
            let pageResult = try await recognizePage(url: renderedPageURL, pageIndex: pageIndex + 1)
            try? FileManager.default.removeItem(at: renderedPageURL)
            let pageText = pageResult.0.text
            let separator = text.isEmpty ? "" : "\n\u{000C}\n"
            let start = text.count + separator.count
            let end = start + pageText.count
            guard end <= limits.maxOCRCharacters else {
                throw ProviderFailure.OCRCharacterLimit(limits.maxOCRCharacters)
            }
            text += separator + pageText
            pages.append(
                PagePayload(
                    pageIndex: pageIndex + 1, characterStart: start, characterEnd: end,
                    text: pageText, confidence: pageResult.1
                )
            )
            documents.append(contentsOf: pageResult.0.documents)
            confidences.append(pageResult.1)
        } catch {
            try? FileManager.default.removeItem(at: renderedPageURL)
            throw error
        }
    }
    guard !text.isEmpty else { throw ProviderFailure.noRecognizedText }
    let engine = if #available(macOS 26.0, *) {
        "RecognizeDocumentsRequest+PDFKit"
    } else {
        "VNRecognizeTextRequest+PDFKit"
    }
    let confidence = confidences.reduce(0, +) / Double(confidences.count)
    return (
        OCRPayload(
            text: text, characterCount: text.count, engine: engine,
            documents: documents, pages: pages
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
            let limits = try OCRLimits(request.requirement?.config)
            if url.pathExtension.lowercased() == "pdf" {
                result = try await recognizePDF(url: url, limits: limits)
            } else {
                result = try await recognizePage(url: url, pageIndex: 1)
            }
            let response = ProviderResponse(
                status: "completed", confidence: result.1, model: result.0.engine,
                version: "2", payload: result.0, privacy: Privacy()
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
