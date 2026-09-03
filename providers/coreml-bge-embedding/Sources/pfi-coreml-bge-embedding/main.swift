import Foundation
import PFICoreMLBGEEmbedding

private let modelID = "BAAI/bge-small-en-v1.5"
private let modelRevision = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
private let queryPrefix = "Represent this sentence for searching relevant passages: "
private let maxFrameBytes = 1_048_576

private struct Arguments {
    let modelPath: URL
    let tokenizerDirectory: URL
    let metadataPath: URL
    let identityPath: URL
    let computePolicy: ComputePolicy

    init() throws {
        var values = Array(CommandLine.arguments.dropFirst())
        func consume(_ name: String) throws -> String {
            guard let index = values.firstIndex(of: name), index + 1 < values.count else {
                throw WorkerProtocolError.invalidFrame("missing required argument \(name)")
            }
            let value = values[index + 1]
            values.removeSubrange(index...(index + 1))
            return value
        }
        modelPath = URL(fileURLWithPath: try consume("--model-path")).standardizedFileURL
        tokenizerDirectory = URL(fileURLWithPath: try consume("--tokenizer-dir")).standardizedFileURL
        metadataPath = URL(fileURLWithPath: try consume("--metadata-path")).standardizedFileURL
        identityPath = URL(fileURLWithPath: try consume("--identity-path")).standardizedFileURL
        let rawPolicy = try consume("--compute-policy")
        guard let policy = ComputePolicy(rawValue: rawPolicy) else {
            throw WorkerProtocolError.invalidFrame("unsupported compute policy: \(rawPolicy)")
        }
        guard values.isEmpty else { throw WorkerProtocolError.invalidFrame("unexpected worker arguments") }
        computePolicy = policy
    }
}

private struct ResultPayload: Encodable {
    let embedding: [Float]
    let dtype = "float32"
    let normalization = "l2"
    let task: String
}

private struct Measurements: Encodable {
    let backend = "coreml"
    let computePolicy: String
    let offline = true
    let modelLoadMS: Double
    let batchItemCount: Int
    let inferenceLatencyMS: Double
    let throughputItemsPerSecond: Double?
    let inputTokenCount: Int
    let maxTokens = CoreMLBGEEmbedder.maxTokens
    let truncated: Bool
    let characterTruncated: Bool
    let pooling = "cls"
    let queryPrefix: String
    let documentPrefix = ""
    let dimensions = CoreMLBGEEmbedder.dimensions
    let vectorBytes = CoreMLBGEEmbedder.dimensions * MemoryLayout<Float>.size
    let workerPeakMemoryBytes: Int64

    enum CodingKeys: String, CodingKey {
        case backend
        case computePolicy = "compute_policy"
        case offline
        case modelLoadMS = "model_load_ms"
        case batchItemCount = "batch_item_count"
        case inferenceLatencyMS = "inference_latency_ms"
        case throughputItemsPerSecond = "throughput_items_per_second"
        case inputTokenCount = "input_token_count"
        case maxTokens = "max_tokens"
        case truncated
        case characterTruncated = "character_truncated"
        case pooling
        case queryPrefix = "query_prefix"
        case documentPrefix = "document_prefix"
        case dimensions
        case vectorBytes = "vector_bytes"
        case workerPeakMemoryBytes = "worker_peak_memory_bytes"
    }
}

private struct ProviderResult: Encodable {
    let schemaVersion = 1
    let status = "completed"
    let confidence = 1.0
    let model = modelID
    let version = modelRevision
    let payload: ResultPayload
    let measurements: Measurements
    let privacy = Privacy()

    struct Privacy: Encodable {
        let scope = "local"
        let bytesUploaded = 0
        enum CodingKeys: String, CodingKey { case scope; case bytesUploaded = "bytes_uploaded" }
    }

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case status, confidence, model, version, payload, measurements, privacy
    }
}

private struct Ready: Encodable {
    let schemaVersion = 1
    let type = "ready"
    let model = modelID
    let revision = modelRevision
    let providerID: String
    let convertedArtifactSHA256: String
    let preprocessingContractSHA256: String
    let outputSchemaSHA256: String
    let conversionLockSHA256: String
    let identitySHA256: String
    let observedMemoryBytes: Int64
    let modelLoadMS: Double
    let computePolicy: String
    let offline = true
    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"; case type, model, revision
        case providerID = "provider_id"
        case convertedArtifactSHA256 = "converted_artifact_sha256"
        case preprocessingContractSHA256 = "preprocessing_contract_sha256"
        case outputSchemaSHA256 = "output_schema_sha256"
        case conversionLockSHA256 = "conversion_lock_sha256"
        case identitySHA256 = "identity_sha256"
        case observedMemoryBytes = "observed_memory_bytes"
        case modelLoadMS = "model_load_ms"
        case computePolicy = "compute_policy"; case offline
    }
}

private struct Heartbeat: Encodable {
    let schemaVersion = 1
    let type = "heartbeat"
    let batchID: String
    enum CodingKeys: String, CodingKey { case schemaVersion = "schema_version"; case type; case batchID = "batch_id" }
}

private struct ResultFrame: Encodable {
    let schemaVersion = 1
    let type = "result"
    let batchID: String
    let requestID: String
    let result: ProviderResult
    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"; case type
        case batchID = "batch_id"; case requestID = "request_id"; case result
    }
}

private struct ErrorFrame: Encodable {
    let schemaVersion = 1
    let type = "error"
    let batchID: String?
    let error: String
    enum CodingKeys: String, CodingKey { case schemaVersion = "schema_version"; case type; case batchID = "batch_id"; case error }
}

private func emit<T: Encodable>(_ value: T) throws {
    var data = try JSONEncoder().encode(value)
    guard data.count <= maxFrameBytes else { throw WorkerProtocolError.frameTooLarge }
    data.append(0x0A)
    FileHandle.standardOutput.write(data)
}

private func run() throws {
    let arguments = try Arguments()
    let verifiedIdentity = try CoreMLBGEIdentity.load(
        identityURL: arguments.identityPath,
        metadataURL: arguments.metadataPath,
        modelURL: arguments.modelPath,
        tokenizerDirectory: arguments.tokenizerDirectory
    )
    let loadStarted = ContinuousClock.now
    let embedder = try CoreMLBGEEmbedder(
        modelURL: arguments.modelPath,
        tokenizerDirectory: arguments.tokenizerDirectory,
        computePolicy: arguments.computePolicy
    )
    let loadDuration = loadStarted.duration(to: .now)
    let modelLoadMS = Double(loadDuration.components.seconds) * 1_000 + Double(loadDuration.components.attoseconds) / 1e15
    let identity = verifiedIdentity.identity
    try emit(Ready(
        providerID: identity.providerID,
        convertedArtifactSHA256: identity.convertedArtifactSHA256,
        preprocessingContractSHA256: identity.preprocessingContractSHA256,
        outputSchemaSHA256: identity.outputSchemaSHA256,
        conversionLockSHA256: identity.conversionLockSHA256,
        identitySHA256: verifiedIdentity.identitySHA256,
        observedMemoryBytes: peakResidentBytes(),
        modelLoadMS: modelLoadMS,
        computePolicy: arguments.computePolicy.rawValue
    ))

    while let line = readLine(strippingNewline: true) {
        guard line.utf8.count <= maxFrameBytes else { throw WorkerProtocolError.frameTooLarge }
        var batchID: String?
        do {
            let frame = try JSONDecoder().decode(WorkerBatchFrame.self, from: Data(line.utf8))
            batchID = frame.batchID
            let requests = try frame.validatedRequests()
            if frame.type == "shutdown" { return }
            guard let batchID = frame.batchID else {
                throw WorkerProtocolError.invalidFrame("batch is missing batch_id")
            }
            try emit(Heartbeat(batchID: batchID))
            let batchStarted = ContinuousClock.now
            for request in requests {
                let prepared = try request.preparedText(queryPrefix: queryPrefix)
                let tokens = embedder.tokenizer.tokenIDs(for: prepared.text)
                let vector = try embedder.encode(tokens)
                let elapsed = batchStarted.duration(to: .now)
                let elapsedMS = Double(elapsed.components.seconds) * 1_000 + Double(elapsed.components.attoseconds) / 1e15
                let measurements = Measurements(
                    computePolicy: arguments.computePolicy.rawValue,
                    modelLoadMS: modelLoadMS,
                    batchItemCount: requests.count,
                    inferenceLatencyMS: elapsedMS,
                    throughputItemsPerSecond: elapsedMS > 0 ? Double(requests.count) / (elapsedMS / 1_000) : nil,
                    inputTokenCount: tokens.inputIDs.count,
                    truncated: tokens.truncated,
                    characterTruncated: prepared.characterTruncated,
                    queryPrefix: queryPrefix,
                    workerPeakMemoryBytes: peakResidentBytes()
                )
                try emit(ResultFrame(batchID: batchID, requestID: request.requestID, result: ProviderResult(payload: ResultPayload(embedding: vector, task: prepared.task), measurements: measurements)))
            }
        } catch {
            try emit(ErrorFrame(batchID: batchID, error: "\(type(of: error)): \(error.localizedDescription)"))
        }
    }
}

do {
    try run()
} catch {
    try? emit(ErrorFrame(batchID: nil, error: "\(type(of: error)): \(error.localizedDescription)"))
    exit(1)
}
