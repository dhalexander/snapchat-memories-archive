import Foundation
import Vision
import ImageIO
import AVFoundation
import CoreGraphics

struct Input: Decodable { let id: String; let path: String; let type: String }
struct Label: Codable { let name: String; let confidence: Float }
struct Result: Codable { let id: String; let text: String; let labels: [Label]; let frames: Int; let error: String? }

func frames(_ input: Input) -> [CGImage] {
    let url = URL(fileURLWithPath: input.path)
    if input.type == "video" {
        let asset = AVURLAsset(url: url)
        let generator = AVAssetImageGenerator(asset: asset)
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: 1600, height: 1600)
        generator.requestedTimeToleranceBefore = CMTime(seconds: 0.35, preferredTimescale: 600)
        generator.requestedTimeToleranceAfter = CMTime(seconds: 0.35, preferredTimescale: 600)
        let seconds = CMTimeGetSeconds(asset.duration)
        let points: [Double] = seconds.isFinite && seconds > 0.5 ? [0.1,0.5,0.85].map { seconds * $0 } : [0]
        var images = points.compactMap { try? generator.copyCGImage(at: CMTime(seconds: $0, preferredTimescale: 600), actualTime: nil) }
        if images.isEmpty, let first = try? generator.copyCGImage(at: .zero, actualTime: nil) { images.append(first) }
        return images
    }
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return [] }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: 1600,
        kCGImageSourceShouldCacheImmediately: true
    ]
    if let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) { return [image] }
    return []
}
func analyze(_ input: Input) -> Result {
    let images = frames(input)
    if images.isEmpty { return Result(id: input.id,text:"",labels:[],frames:0,error:"Unable to decode media") }
    var lines = [String](), seen = Set<String>(), labels = [String:Float]()
    var completed = 0, ocrCount = 0, classifyCount = 0
    var errors = [String]()
    for image in images {
        let ocr = VNRecognizeTextRequest()
        ocr.recognitionLevel = .accurate
        ocr.usesLanguageCorrection = true
        let classifier = VNClassifyImageRequest()
        let handler = VNImageRequestHandler(cgImage: image, options: [:])
        var worked = false
        do {
            do { try handler.perform([ocr]) }
            catch { ocr.usesCPUOnly = true; try handler.perform([ocr]) }
            worked = true; ocrCount += 1
            for observation in ocr.results ?? [] {
                if let line = observation.topCandidates(1).first?.string, !line.isEmpty, seen.insert(line.lowercased()).inserted { lines.append(line) }
            }
        } catch { errors.append("OCR: "+error.localizedDescription) }
        do {
            do { try handler.perform([classifier]) }
            catch { classifier.usesCPUOnly = true; try handler.perform([classifier]) }
            worked = true; classifyCount += 1
            for observation in (classifier.results ?? []).prefix(12) where observation.confidence >= 0.05 {
                labels[observation.identifier] = max(labels[observation.identifier] ?? 0, observation.confidence)
            }
        } catch { errors.append("Classification: "+error.localizedDescription) }
        if worked { completed += 1 }
    }
    let ranked = labels.map { Label(name:$0.key,confidence:$0.value) }.sorted { $0.confidence > $1.confidence }
    return Result(id:input.id,text:lines.joined(separator:"\n"),labels:Array(ranked.prefix(25)),frames:completed,error:(ocrCount==0 || classifyCount==0) ? errors.prefix(2).joined(separator:"; ") : nil)
}
let decoder = JSONDecoder()
let encoder = JSONEncoder()
while let line = readLine() {
    autoreleasepool {
        do {
            let input = try decoder.decode(Input.self, from: Data(line.utf8))
            let result = analyze(input)
            let output = try encoder.encode(result)
            print(String(decoding:output,as:UTF8.self))
        } catch {
            print("{\"id\":\"\",\"text\":\"\",\"labels\":[],\"frames\":0,\"error\":\"Invalid request\"}")
        }
        fflush(stdout)
    }
}
