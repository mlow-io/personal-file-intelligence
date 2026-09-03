// swift-tools-version: 6.0
import PackageDescription

// The package intentionally has no model or tokenizer dependency.  Both are
// supplied as paths at process launch, which keeps model assets out of source
// control and makes the worker safe to run in an offline ledger job.
let package = Package(
    name: "PFICoreMLBGEEmbedding",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "PFICoreMLBGEEmbedding", targets: ["PFICoreMLBGEEmbedding"]),
        .executable(name: "pfi-coreml-bge-embedding", targets: ["pfi-coreml-bge-embedding"]),
    ],
    targets: [
        .target(name: "PFICoreMLBGEEmbedding"),
        .executableTarget(
            name: "pfi-coreml-bge-embedding",
            dependencies: ["PFICoreMLBGEEmbedding"]
        ),
        .testTarget(
            name: "PFICoreMLBGEEmbeddingTests",
            dependencies: ["PFICoreMLBGEEmbedding"]
        ),
    ]
)
