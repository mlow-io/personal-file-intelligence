import Foundation
import Testing
@testable import PFICoreMLBGEEmbedding

@Suite("BGE tokenizer public reference fixture")
struct BERTTokenizerTests {
    private let queryPrefix = "Represent this sentence for searching relevant passages: "
    private let revision = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"

    @Test("matches every pinned public BGE tensor boundary")
    func matchesReferenceFixture() throws {
        let fixture = try fixtureObject()
        let tokenizer = try BERTTokenizer(vocabularyURL: tokenizerDirectory().appendingPathComponent("vocab.txt"))
        let cases = try #require(fixture["cases"] as? [[String: Any]])
        for item in cases {
            let name = try #require(item["name"] as? String)
            let task = try #require(item["task"] as? String)
            let source = source(for: name)
            let request = try request(name: name, task: task, text: source)
            if item["refused"] as? Bool == true {
                #expect(throws: WorkerProtocolError.self, "refusal differs for \(name)") {
                    try request.preparedText(queryPrefix: queryPrefix)
                }
                continue
            }
            let prepared = try request.preparedText(queryPrefix: queryPrefix)
            #expect(prepared.characterTruncated == (item["character_truncated"] as? Bool), "character truncation differs for \(name)")
            let output = tokenizer.tokenIDs(for: prepared.text)
            #expect(output.inputIDs == (item["input_ids"] as? [Int]), "input IDs differ for \(name)")
            #expect(output.attentionMask == (item["attention_mask"] as? [Int]), "attention mask differs for \(name)")
            #expect(output.tokenTypeIDs == (item["token_type_ids"] as? [Int]), "type IDs differ for \(name)")
            #expect(output.uncappedTokenCount == (item["uncapped_token_count"] as? Int), "uncapped count differs for \(name)")
            #expect(output.truncated == (item["truncated"] as? Bool), "truncation differs for \(name)")
        }
    }

    @Test("refuses whitespace before model execution")
    func refusesWhitespace() throws {
        let data = """
        {"request_id":"empty","task":"search_document","text":"   \\n\\t"}
        """.data(using: .utf8)!
        let request = try JSONDecoder().decode(WorkerRequest.self, from: data)
        #expect(throws: WorkerProtocolError.self) {
            try request.preparedText(queryPrefix: queryPrefix)
        }
    }

    @Test("prefers extracted evidence over request text and bounds characters")
    func extractionAndCharacterBound() throws {
        let oversized = String(repeating: "a", count: 100_001)
        let requestData = try JSONSerialization.data(withJSONObject: [
            "request_id": "evidence",
            "task": "search_query",
            "text": "ignored",
            "evidence_inputs": [
                ["kind": "text.extract", "payload": ["text": oversized]],
            ],
        ])
        let request = try JSONDecoder().decode(WorkerRequest.self, from: requestData)
        let prepared = try request.preparedText(queryPrefix: queryPrefix)
        #expect(prepared.task == "search_query")
        #expect(prepared.characterTruncated)
        #expect(prepared.text == queryPrefix + String(repeating: "a", count: 100_000))
    }

    private func tokenizerDirectory() throws -> URL {
        let defaultURL = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".cache/huggingface/hub/models--BAAI--bge-small-en-v1.5/snapshots/\(revision)")
        guard FileManager.default.fileExists(atPath: defaultURL.appendingPathComponent("vocab.txt").path) else {
            throw CocoaError(.fileNoSuchFile)
        }
        return defaultURL
    }

    private func fixtureObject() throws -> [String: Any] {
        var directory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        for _ in 0..<8 {
            let candidate = directory.appendingPathComponent("tests/fixtures/m9/bge_small_en_v1_5_reference.v1.json")
            if FileManager.default.fileExists(atPath: candidate.path) {
                let data = try Data(contentsOf: candidate)
                return try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
            }
            directory.deleteLastPathComponent()
        }
        throw CocoaError(.fileNoSuchFile)
    }

    private func source(for name: String) -> String {
        switch name {
        case "boundary-2-empty-refusal": ""
        case "whitespace-space-refusal": "   "
        case "whitespace-newline-refusal": "\n\t"
        case "boundary-64": String(repeating: "token ", count: 62).trimmingCharacters(in: .whitespaces)
        case "boundary-256": String(repeating: "token ", count: 254).trimmingCharacters(in: .whitespaces)
        case "boundary-511": String(repeating: "token ", count: 509).trimmingCharacters(in: .whitespaces)
        case "boundary-512": String(repeating: "token ", count: 510).trimmingCharacters(in: .whitespaces)
        case "boundary-513": String(repeating: "token ", count: 511).trimmingCharacters(in: .whitespaces)
        case "punctuation-document": "Receipt #42: paid $19.95; card ending 1234."
        case "unicode-query": "Résumé café — naïve coöperation ✓"
        case "trimmed-document": " \nReceipt with outer whitespace.\t "
        case "character-ceiling": String(repeating: "a", count: 100_001)
        default: fatalError("unknown fixture case \(name)")
        }
    }

    private func request(name: String, task: String, text: String) throws -> WorkerRequest {
        let data = try JSONSerialization.data(withJSONObject: [
            "request_id": name,
            "task": task,
            "text": text,
        ])
        return try JSONDecoder().decode(WorkerRequest.self, from: data)
    }
}
