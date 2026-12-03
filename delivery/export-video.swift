// Export the actual asciinema output/timing to MP4 on macOS, without FFmpeg.
// Usage: swift delivery/export-video.swift session.cast strategies.mp4
import AppKit
import AVFoundation
import CoreVideo

func fail(_ message: String) -> Never {
    fputs(message + "\n", stderr)
    exit(1)
}
guard CommandLine.arguments.count == 3 else { fail("Usage: swift export-video.swift INPUT.cast OUTPUT.mp4") }
let inputURL = URL(fileURLWithPath: CommandLine.arguments[1])
let outputURL = URL(fileURLWithPath: CommandLine.arguments[2])
guard !FileManager.default.fileExists(atPath: outputURL.path) else { fail("Output already exists; choose a new path") }
let source = try String(contentsOf: inputURL, encoding: .utf8)
var events: [(Double, String)] = []
for line in source.split(separator: "\n").dropFirst() {
    guard let data = String(line).data(using: .utf8),
          let event = try JSONSerialization.jsonObject(with: data) as? [Any],
          event.count == 3, let timestamp = event[0] as? Double,
          let type = event[1] as? String, type == "o",
          let text = event[2] as? String else { continue }
    events.append((timestamp, text))
}
guard let last = events.last, last.0 > 0 else { fail("No recorded output") }
let duration = last.0 + 3
guard duration < 1200 else { fail("Session exceeds 20 minutes; export chapters separately") }
let width = 1920
let height = 1080
let fps: Int32 = 4
let writer = try AVAssetWriter(outputURL: outputURL, fileType: .mp4)
let settings: [String: Any] = [
    AVVideoCodecKey: AVVideoCodecType.h264,
    AVVideoWidthKey: width, AVVideoHeightKey: height,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 1_600_000]
]
let video = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
video.expectsMediaDataInRealTime = false
let attributes: [String: Any] = [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
    kCVPixelBufferWidthKey as String: width,
    kCVPixelBufferHeightKey as String: height,
    kCVPixelBufferCGImageCompatibilityKey as String: true,
    kCVPixelBufferCGBitmapContextCompatibilityKey as String: true
]
let adapter = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: video, sourcePixelBufferAttributes: attributes)
guard writer.canAdd(video) else { fail("Cannot configure video writer") }
writer.add(video)
guard writer.startWriting() else { fail("Cannot start writer: \(String(describing: writer.error))") }
writer.startSession(atSourceTime: .zero)
let font = NSFont.monospacedSystemFont(ofSize: 18, weight: .regular)
let style: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: NSColor(calibratedRed: 0.85, green: 0.9, blue: 1, alpha: 1)]
let heading: [NSAttributedString.Key: Any] = [.font: NSFont.monospacedSystemFont(ofSize: 24, weight: .semibold), .foregroundColor: NSColor.white]
let ansi = try NSRegularExpression(pattern: "\u{001B}\\[[0-?]*[ -/]*[@-~]")
var text = ""
var cursor = 0
let frames = Int(ceil(duration * Double(fps)))
for frame in 0..<frames {
    autoreleasepool {
        let timestamp = Double(frame) / Double(fps)
        while cursor < events.count && events[cursor].0 <= timestamp {
            let raw = events[cursor].1
            let clean = ansi.stringByReplacingMatches(in: raw, range: NSRange(raw.startIndex..., in: raw), withTemplate: "")
            text += clean.replacingOccurrences(of: "\r", with: "")
            cursor += 1
        }
        if text.count > 40_000 { text = String(text.suffix(30_000)) }
        var rows: [String] = []
        for line in text.components(separatedBy: "\n") {
            var rest = line
            repeat {
                rows.append(String(rest.prefix(165)))
                rest = String(rest.dropFirst(min(rest.count, 165)))
            } while !rest.isEmpty
        }
        var pixelBuffer: CVPixelBuffer?
        guard let pool = adapter.pixelBufferPool,
              CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pixelBuffer) == kCVReturnSuccess,
              let buffer = pixelBuffer else { fail("Cannot allocate frame") }
        CVPixelBufferLockBaseAddress(buffer, [])
        let bitmapInfo = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
        guard let context = CGContext(data: CVPixelBufferGetBaseAddress(buffer), width: width, height: height,
                                      bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer),
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: bitmapInfo) else { fail("Cannot draw frame") }
        context.setFillColor(CGColor(red: 0.035, green: 0.055, blue: 0.09, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        context.translateBy(x: 0, y: CGFloat(height))
        context.scaleBy(x: 1, y: -1)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        NSAttributedString(string: "TimePilot | Rolling / Blue-Green / Canary / A-B / Shadow", attributes: heading).draw(at: NSPoint(x: 28, y: 20))
        let clock = String(format: "Recorded terminal session | %02d:%02d / %02d:%02d", Int(timestamp)/60, Int(timestamp)%60, Int(duration)/60, Int(duration)%60)
        NSAttributedString(string: clock, attributes: style).draw(at: NSPoint(x: 28, y: 60))
        for (index, row) in rows.suffix(40).enumerated() {
            NSAttributedString(string: row, attributes: style).draw(at: NSPoint(x: 28, y: 110 + index * 23))
        }
        NSGraphicsContext.restoreGraphicsState()
        CVPixelBufferUnlockBaseAddress(buffer, [])
        while !video.isReadyForMoreMediaData {
            if writer.status == .failed { fail("Encoding failed: \(String(describing: writer.error))") }
            Thread.sleep(forTimeInterval: 0.005)
        }
        guard adapter.append(buffer, withPresentationTime: CMTime(value: Int64(frame), timescale: fps)) else {
            fail("Cannot append frame: \(String(describing: writer.error))")
        }
    }
}
video.markAsFinished()
let finished = DispatchSemaphore(value: 0)
writer.finishWriting { finished.signal() }
finished.wait()
guard writer.status == .completed else { fail("Export failed: \(String(describing: writer.error))") }
print("Exported \(frames) frames; \(Int(duration)) seconds; \(outputURL.path)")
