import CoreML
import CryptoKit
import Foundation

public enum ComputePolicy: String, CaseIterable, Codable, Sendable {
    case cpuOnly
    case cpuAndGPU
    case all

    var units: MLComputeUnits {
        switch self {
        case .cpuOnly: .cpuOnly
        case .cpuAndGPU: .cpuAndGPU
        case .all: .all
        }
    }
}

public enum CoreMLBGEError: Error, LocalizedError, Sendable {
    case modelPathMissing(URL)
    case unsupportedInput(String)
    case missingOutput
    case invalidOutput
    case invalidIdentity(String)

    public var errorDescription: String? {
        switch self {
        case .modelPathMissing(let url): "Core ML model path does not exist: \(url.path)"
        case .unsupportedInput(let name): "Core ML BGE model does not declare required input \(name)"
        case .missingOutput: "Core ML BGE model did not produce a multi-array output"
        case .invalidOutput: "Core ML BGE output did not contain a finite 384d CLS vector"
        case .invalidIdentity(let message): message
        }
    }
}

public final class CoreMLBGEEmbedder: @unchecked Sendable {
    public static let dimensions = 384
    public static let maxTokens = 512

    private let model: MLModel
    public let tokenizer: BERTTokenizer
    public let computePolicy: ComputePolicy
    private let compiledTemporaryURL: URL?

    public init(modelURL: URL, tokenizerDirectory: URL, computePolicy: ComputePolicy) throws {
        guard FileManager.default.fileExists(atPath: modelURL.path) else {
            throw CoreMLBGEError.modelPathMissing(modelURL)
        }
        let resolvedModelURL: URL
        if modelURL.pathExtension == "mlmodelc" {
            resolvedModelURL = modelURL
            compiledTemporaryURL = nil
        } else {
            resolvedModelURL = try MLModel.compileModel(at: modelURL)
            compiledTemporaryURL = resolvedModelURL
        }
        let configuration = MLModelConfiguration()
        configuration.computeUnits = computePolicy.units
        self.model = try MLModel(contentsOf: resolvedModelURL, configuration: configuration)
        self.tokenizer = try BERTTokenizer(vocabularyURL: tokenizerDirectory.appendingPathComponent("vocab.txt"))
        self.computePolicy = computePolicy
        for name in ["input_ids", "attention_mask", "token_type_ids"] where model.modelDescription.inputDescriptionsByName[name] == nil {
            throw CoreMLBGEError.unsupportedInput(name)
        }
    }

    deinit {
        if let compiledTemporaryURL {
            try? FileManager.default.removeItem(at: compiledTemporaryURL)
        }
    }

    public func encode(_ input: TokenizedInput) throws -> [Float] {
        let provider = try MLDictionaryFeatureProvider(dictionary: [
            "input_ids": try multiArray(input.inputIDs),
            "attention_mask": try multiArray(input.attentionMask),
            "token_type_ids": try multiArray(input.tokenTypeIDs),
        ])
        let output = try model.prediction(from: provider)
        guard let values = output.featureValue(for: "last_hidden_state")?.multiArrayValue else {
            throw CoreMLBGEError.missingOutput
        }
        let vector = try readCLS(values)
        return try normalize(vector)
    }

    private func multiArray(_ values: [Int]) throws -> MLMultiArray {
        // The converted model must expose a variable-length sequence dimension.
        // Deliberately do not pad to 512: the canonical Python provider pads
        // only to the longest item in its current batch.
        let array = try MLMultiArray(shape: [1, NSNumber(value: values.count)], dataType: .int32)
        let pointer = array.dataPointer.bindMemory(to: Int32.self, capacity: values.count)
        for (index, value) in values.enumerated() { pointer[index] = Int32(value) }
        return array
    }

    private func readCLS(_ array: MLMultiArray) throws -> [Float] {
        let shape = array.shape.map(\.intValue)
        let strides = array.strides.map(\.intValue)
        // Converted BERT last_hidden_state is [batch, sequence, hidden].
        // Honor MLMultiArray strides rather than assuming a contiguous layout.
        guard shape.count == 3, shape[0] == 1, shape[1] >= 1,
              shape[1] <= Self.maxTokens, shape[2] == Self.dimensions,
              strides.count == 3 else { throw CoreMLBGEError.invalidOutput }
        let pointer = array.dataPointer
        let values: [Float]
        switch array.dataType {
        case .float32:
            let source = pointer.bindMemory(to: Float.self, capacity: array.count)
            values = (0..<Self.dimensions).map { source[$0 * strides[2]] }
        case .double:
            let source = pointer.bindMemory(to: Double.self, capacity: array.count)
            values = (0..<Self.dimensions).map { Float(source[$0 * strides[2]]) }
        case .float16:
            let source = pointer.bindMemory(to: UInt16.self, capacity: array.count)
            values = (0..<Self.dimensions).map { Float(Float16(bitPattern: source[$0 * strides[2]])) }
        default:
            throw CoreMLBGEError.invalidOutput
        }
        guard values.allSatisfy(\.isFinite) else { throw CoreMLBGEError.invalidOutput }
        return values
    }

    private func normalize(_ values: [Float]) throws -> [Float] {
        let squared = values.reduce(0.0) { $0 + Double($1) * Double($1) }
        let norm = sqrt(squared)
        guard norm.isFinite && norm > 0 else { throw CoreMLBGEError.invalidOutput }
        return values.map { Float(Double($0) / norm) }
    }
}

/// The repository pins this manifest while the generated package and its
/// conversion metadata remain outside Git. Startup checks both sides before
/// loading the model, so a substituted path cannot reuse a registered release.
public struct CoreMLBGEIdentity: Decodable, Sendable, Equatable {
    public let schemaVersion: Int
    public let providerID: String
    public let modelID: String
    public let revision: String
    public let convertedArtifactSHA256: String
    public let fixtureSHA256: String
    public let conversionLockSHA256: String
    public let preprocessingContractSHA256: String
    public let outputSchemaSHA256: String
    public let vocabularySHA256: String

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case providerID = "provider_id"
        case modelID = "model_id"
        case revision
        case convertedArtifactSHA256 = "converted_artifact_sha256"
        case fixtureSHA256 = "fixture_sha256"
        case conversionLockSHA256 = "conversion_lock_sha256"
        case preprocessingContractSHA256 = "preprocessing_contract_sha256"
        case outputSchemaSHA256 = "output_schema_sha256"
        case vocabularySHA256 = "vocabulary_sha256"
    }

    public static func load(
        identityURL: URL, metadataURL: URL, modelURL: URL, tokenizerDirectory: URL
    ) throws -> (identity: Self, identitySHA256: String) {
        let data = try Data(contentsOf: identityURL)
        let identity = try JSONDecoder().decode(Self.self, from: data)
        guard identity.schemaVersion == 1,
              identity.providerID == "coreml-bge-small-en-v1.5",
              identity.modelID == "BAAI/bge-small-en-v1.5",
              identity.revision == "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
              identity.fixtureSHA256 == "ede68a7f7a679bb07d412991e031038a6caabf087f5a94b8633962d410921845",
              identity.conversionLockSHA256 == "f24a6df59021046c2c30429e3746a0249d1c4125addcd56ad7c45232db84d57f",
              identity.preprocessingContractSHA256 == "83b8c0a3f5d59fed1e412068ba50d31198ee5f237f675992baa76262914673bf",
              identity.outputSchemaSHA256 == "61a9687f17d57a4d9044faa638419caf7425d802d5149338cb5e3d9fae77c827",
              identity.vocabularySHA256 == "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
              Self.isSHA256(identity.convertedArtifactSHA256),
              Self.isSHA256(identity.fixtureSHA256),
              Self.isSHA256(identity.conversionLockSHA256),
              Self.isSHA256(identity.preprocessingContractSHA256),
              Self.isSHA256(identity.outputSchemaSHA256),
              Self.isSHA256(identity.vocabularySHA256) else {
            throw CoreMLBGEError.invalidIdentity("invalid pinned Core ML BGE identity")
        }
        let metadataValue = try JSONSerialization.jsonObject(with: Data(contentsOf: metadataURL))
        guard let metadata = metadataValue as? [String: Any],
              metadata["schema_version"] as? Int == 1,
              metadata["offline_only"] as? Bool == true,
              metadata["fixture_sha256"] as? String == identity.fixtureSHA256,
              metadata["toolchain_lock_sha256"] as? String == identity.conversionLockSHA256,
              (metadata["package"] as? [String: Any])?["sha256"] as? String == identity.convertedArtifactSHA256,
              (metadata["model"] as? [String: Any])?["model_id"] as? String == identity.modelID,
              (metadata["model"] as? [String: Any])?["revision"] as? String == identity.revision,
              ((metadata["parity"] as? [String: Any])?["status"] as? String) == "passed" else {
            throw CoreMLBGEError.invalidIdentity("generated metadata does not match the pinned Core ML identity")
        }
        guard try sha256Tree(modelURL) == identity.convertedArtifactSHA256 else {
            throw CoreMLBGEError.invalidIdentity("generated Core ML package digest does not match the pinned identity")
        }
        guard try sha256File(tokenizerDirectory.appendingPathComponent("vocab.txt")) == identity.vocabularySHA256 else {
            throw CoreMLBGEError.invalidIdentity("BGE vocabulary digest does not match the pinned identity")
        }
        return (identity, try sha256File(identityURL))
    }

    private static func isSHA256(_ value: String) -> Bool {
        value.count == 64 && value.unicodeScalars.allSatisfy {
            (48...57).contains($0.value) || (97...102).contains($0.value)
        }
    }

    private static func sha256File(_ url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var digest = SHA256()
        while true {
            let chunk = try handle.read(upToCount: 1_048_576) ?? Data()
            if chunk.isEmpty { break }
            digest.update(data: chunk)
        }
        return digest.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private static func sha256Tree(_ url: URL) throws -> String {
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory), isDirectory.boolValue else {
            throw CoreMLBGEError.invalidIdentity("expected generated Core ML package directory")
        }
        let keys: Set<URLResourceKey> = [.isDirectoryKey, .isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey]
        let children = try FileManager.default.subpathsOfDirectory(atPath: url.path).sorted()
        var digest = SHA256()
        for relative in children {
            let child = url.appendingPathComponent(relative)
            let values = try child.resourceValues(forKeys: keys)
            guard values.isSymbolicLink != true else {
                throw CoreMLBGEError.invalidIdentity("generated Core ML package contains a symlink")
            }
            if values.isDirectory == true {
                digest.update(data: Data("D \(relative)\n".utf8))
            } else if values.isRegularFile == true, let size = values.fileSize {
                digest.update(data: Data("F \(relative) \(size) ".utf8))
                guard let fileDigest = Data(hexadecimalString: try sha256File(child)) else {
                    throw CoreMLBGEError.invalidIdentity("could not encode generated package file digest")
                }
                digest.update(data: fileDigest)
                digest.update(data: Data("\n".utf8))
            } else {
                throw CoreMLBGEError.invalidIdentity("generated Core ML package contains a special entry")
            }
        }
        return digest.finalize().map { String(format: "%02x", $0) }.joined()
    }
}

private extension Data {
    init?(hexadecimalString: String) {
        guard hexadecimalString.count.isMultiple(of: 2) else { return nil }
        var bytes: [UInt8] = []
        bytes.reserveCapacity(hexadecimalString.count / 2)
        var index = hexadecimalString.startIndex
        while index < hexadecimalString.endIndex {
            let next = hexadecimalString.index(index, offsetBy: 2)
            guard let byte = UInt8(hexadecimalString[index..<next], radix: 16) else { return nil }
            bytes.append(byte)
            index = next
        }
        self.init(bytes)
    }
}
