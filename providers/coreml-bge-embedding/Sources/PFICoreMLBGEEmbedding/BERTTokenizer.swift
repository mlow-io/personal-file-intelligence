import Foundation

public enum BERTTokenizerError: Error, LocalizedError, Sendable {
    case missingVocabulary(URL)
    case malformedVocabulary(URL)
    case missingSpecialToken(String)

    public var errorDescription: String? {
        switch self {
        case .missingVocabulary(let url): "BGE vocabulary is missing at \(url.path)"
        case .malformedVocabulary(let url): "BGE vocabulary is malformed at \(url.path)"
        case .missingSpecialToken(let token): "BGE vocabulary lacks required token \(token)"
        }
    }
}

/// A small, self-contained port of the BERT basic + WordPiece tokenizer.
///
/// `swift-transformers` was evaluated first, but its tokenizer loading API is
/// Hub-oriented and its public BERT surface does not provide the exact local
/// `tokenizer.json` / tensors contract required by this worker.  Keeping this
/// implementation local also makes the no-network guarantee mechanically
/// obvious.  It intentionally supports only the frozen BGE BERT contract.
public struct BERTTokenizer: Sendable {
    public static let maximumWordPieceCharacters = 100

    private let vocabulary: [String: Int]
    private let unknownID: Int
    private let clsID: Int
    private let sepID: Int

    public init(vocabularyURL: URL) throws {
        guard FileManager.default.isReadableFile(atPath: vocabularyURL.path) else {
            throw BERTTokenizerError.missingVocabulary(vocabularyURL)
        }
        let contents = try String(contentsOf: vocabularyURL, encoding: .utf8)
        var values: [String: Int] = [:]
        let lines = contents.split(separator: "\n", omittingEmptySubsequences: false)
        for (index, line) in lines.enumerated() {
            let token = String(line).trimmingCharacters(in: .newlines)
            // Hugging Face vocab.txt conventionally ends with one LF.  That
            // terminator does not represent an empty vocabulary entry.
            if token.isEmpty && index == lines.count - 1 && contents.hasSuffix("\n") { continue }
            guard !token.isEmpty, values[token] == nil else {
                throw BERTTokenizerError.malformedVocabulary(vocabularyURL)
            }
            values[token] = index
        }
        guard let unknownID = values["[UNK]"] else { throw BERTTokenizerError.missingSpecialToken("[UNK]") }
        guard let clsID = values["[CLS]"] else { throw BERTTokenizerError.missingSpecialToken("[CLS]") }
        guard let sepID = values["[SEP]"] else { throw BERTTokenizerError.missingSpecialToken("[SEP]") }
        self.vocabulary = values
        self.unknownID = unknownID
        self.clsID = clsID
        self.sepID = sepID
    }

    public func tokenIDs(for text: String, maxTokens: Int = 512) -> TokenizedInput {
        precondition(maxTokens >= 2)
        let pieces = basicTokenize(text).flatMap(wordPieceTokenize)
        let uncappedTokenCount = pieces.count + 2
        let usable = max(0, maxTokens - 2)
        let cappedPieces = pieces.prefix(usable)
        let ids = [clsID] + cappedPieces.map { vocabulary[$0] ?? unknownID } + [sepID]
        return TokenizedInput(
            inputIDs: ids,
            attentionMask: Array(repeating: 1, count: ids.count),
            tokenTypeIDs: Array(repeating: 0, count: ids.count),
            uncappedTokenCount: uncappedTokenCount,
            truncated: uncappedTokenCount > maxTokens
        )
    }

    private func basicTokenize(_ text: String) -> [String] {
        let cleaned = clean(text)
        let chineseSeparated = cleaned.unicodeScalars.map { scalar -> String in
            isChinese(scalar.value) ? " \(Character(scalar)) " : String(scalar)
        }.joined()
        let whitespaceSeparated = chineseSeparated.split(whereSeparator: { $0.isWhitespace })
        var result: [String] = []
        for source in whitespaceSeparated {
            let normalized = stripAccents(String(source).lowercased())
            var current = ""
            for scalar in normalized.unicodeScalars {
                if isPunctuation(scalar) {
                    if !current.isEmpty { result.append(current); current = "" }
                    result.append(String(scalar))
                } else {
                    current.unicodeScalars.append(scalar)
                }
            }
            if !current.isEmpty { result.append(current) }
        }
        return result
    }

    private func wordPieceTokenize(_ word: String) -> [String] {
        let scalars = Array(word.unicodeScalars)
        guard scalars.count <= Self.maximumWordPieceCharacters else { return ["[UNK]"] }
        var start = 0
        var pieces: [String] = []
        while start < scalars.count {
            var end = scalars.count
            var piece: String?
            while start < end {
                let raw = String(String.UnicodeScalarView(scalars[start..<end]))
                let candidate = start == 0 ? raw : "##\(raw)"
                if vocabulary[candidate] != nil {
                    piece = candidate
                    break
                }
                end -= 1
            }
            guard let piece else { return ["[UNK]"] }
            pieces.append(piece)
            start = end
        }
        return pieces
    }

    private func clean(_ text: String) -> String {
        text.unicodeScalars.compactMap { scalar -> String? in
            if scalar.value == 0 || scalar.value == 0xFFFD || isControl(scalar) { return nil }
            return CharacterSet.whitespacesAndNewlines.contains(scalar) ? " " : String(scalar)
        }.joined()
    }

    private func stripAccents(_ text: String) -> String {
        String(text.decomposedStringWithCanonicalMapping.unicodeScalars.filter {
            !CharacterSet.nonBaseCharacters.contains($0)
        })
    }

    private func isControl(_ scalar: Unicode.Scalar) -> Bool {
        scalar.value != 9 && scalar.value != 10 && scalar.value != 13 && CharacterSet.controlCharacters.contains(scalar)
    }

    private func isPunctuation(_ scalar: Unicode.Scalar) -> Bool {
        let value = scalar.value
        if (33...47).contains(value) || (58...64).contains(value) || (91...96).contains(value) || (123...126).contains(value) {
            return true
        }
        switch scalar.properties.generalCategory {
        case .connectorPunctuation, .dashPunctuation, .openPunctuation,
             .closePunctuation, .initialPunctuation, .finalPunctuation,
             .otherPunctuation:
            return true
        default:
            return false
        }
    }

    private func isChinese(_ value: UInt32) -> Bool {
        (0x4E00...0x9FFF).contains(value) || (0x3400...0x4DBF).contains(value)
            || (0x20000...0x2A6DF).contains(value) || (0x2A700...0x2B73F).contains(value)
            || (0x2B740...0x2B81F).contains(value) || (0x2B820...0x2CEAF).contains(value)
            || (0xF900...0xFAFF).contains(value) || (0x2F800...0x2FA1F).contains(value)
    }
}

public struct TokenizedInput: Equatable, Sendable {
    public let inputIDs: [Int]
    public let attentionMask: [Int]
    public let tokenTypeIDs: [Int]
    public let uncappedTokenCount: Int
    public let truncated: Bool

    public init(inputIDs: [Int], attentionMask: [Int], tokenTypeIDs: [Int], uncappedTokenCount: Int, truncated: Bool) {
        self.inputIDs = inputIDs
        self.attentionMask = attentionMask
        self.tokenTypeIDs = tokenTypeIDs
        self.uncappedTokenCount = uncappedTokenCount
        self.truncated = truncated
    }
}
