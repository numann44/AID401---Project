// Recognize English text in one rendered crop using the local macOS Vision framework.
import Foundation
import Vision

let layout = CommandLine.arguments.dropFirst(2).elementsEqual(["--layout"])
guard CommandLine.arguments.count == 2 || layout else {
    FileHandle.standardError.write(Data("Usage: swift ocr_crop.swift crop.png [--layout]\n".utf8))
    exit(2)
}

let image = URL(fileURLWithPath: CommandLine.arguments[1])
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["en-US"]
request.usesLanguageCorrection = false
try VNImageRequestHandler(url: image).perform([request])
struct TextBox: Encodable {
    let text: String
    let box: [CGFloat]
}

let observations = (request.results ?? []).compactMap { observation -> TextBox? in
    guard let candidate = observation.topCandidates(1).first else { return nil }
    let rect = observation.boundingBox
    return TextBox(text: candidate.string, box: [rect.minX, 1 - rect.maxY, rect.maxX, 1 - rect.minY])
}
let encoder = JSONEncoder()
let output = layout ? try encoder.encode(observations) : try encoder.encode(observations.map { $0.text })
FileHandle.standardOutput.write(output)
