// Usage: read-mirror x y width height "expected line" < upright-screenshot.png
// Coordinates are fractions of the image, with origin at the top left.
// No screenshot or recognized text is written to disk or stdout.
import Foundation
import ImageIO
import Vision

func normalized(_ text: String) -> String {
    // Vision may render a freestanding middle dot as a bullet. Do not strip
    // punctuation from numbers or accept missing separators.
    text.lowercased().split(whereSeparator: { $0.isWhitespace })
        .map { $0 == "•" ? "·" : String($0) }
        .joined(separator: " ")
}

let args = CommandLine.arguments
guard args.count == 6,
      let x = Double(args[1]), let y = Double(args[2]),
      let width = Double(args[3]), let height = Double(args[4]),
      x >= 0, y >= 0, width > 0, height > 0,
      x + width <= 1, y + height <= 1,
      !normalized(args[5]).isEmpty else { exit(2) }

let data = FileHandle.standardInput.readDataToEndOfFile()
guard let source = CGImageSourceCreateWithData(data as CFData, nil),
      CGImageSourceGetCount(source) == 1,
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(2) }

// Round inward so the crop cannot include text outside the requested region.
let w = Double(image.width), h = Double(image.height)
let left = ceil(x * w), top = ceil(y * h)
let rect = CGRect(x: left, y: top, width: floor((x + width) * w) - left,
                  height: floor((y + height) * h) - top)
guard rect.size.width >= 1, rect.size.height >= 1, let crop = image.cropping(to: rect) else { exit(2) }

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
do {
    try VNImageRequestHandler(cgImage: crop).perform([request])
} catch {
    exit(3)
}
let expected = normalized(args[5])
for observation in request.results ?? [] {
    if let line = observation.topCandidates(1).first, normalized(line.string) == expected {
        exit(0)
    }
}
exit(1)
