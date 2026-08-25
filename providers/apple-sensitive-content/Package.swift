// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "PFIAppleSensitiveContent",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "pfi-apple-sensitive-content", targets: ["PFIAppleSensitiveContent"])],
    targets: [.executableTarget(name: "PFIAppleSensitiveContent")]
)
