// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "PFIAppleVisionOCR",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "pfi-apple-vision-ocr", targets: ["PFIAppleVisionOCR"])],
    targets: [.executableTarget(name: "PFIAppleVisionOCR")]
)
