import Foundation
import Vision
import AppKit

func recognize(_ path: String, _ region: [Int]?) -> String? {
    guard let img = NSImage(contentsOfFile: path),
          var cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        return nil
    }
    var ox = 0, oy = 0
    if let r = region, r.count == 4,
       let cropped = cg.cropping(to: CGRect(x: r[0], y: r[1], width: r[2], height: r[3])) {
        cg = cropped; ox = r[0]; oy = r[1]
    }
    var scale = 1.0
    if cg.width < 400 {
        scale = 4.0
        let sw = Int(Double(cg.width) * scale), sh = Int(Double(cg.height) * scale)
        let ctx = CGContext(data: nil, width: sw + 80, height: sh + 80, bitsPerComponent: 8, bytesPerRow: 0,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: sw + 80, height: sh + 80))
        ctx.interpolationQuality = .high
        ctx.draw(cg, in: CGRect(x: 40, y: 40, width: sw, height: sh))
        cg = ctx.makeImage()!
    }

    let W = Double(cg.width), H = Double(cg.height)
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    req.recognitionLanguages = ["en-US", "ru-RU"]

    try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])

    var out: [[String: Any]] = []
    for obs in req.results ?? [] {
        guard let cand = obs.topCandidates(1).first else { continue }
        let b = obs.boundingBox
        out.append([
            "t": cand.string, "c": Double(cand.confidence),
            "x": Int((b.minX * W - (scale > 1 ? 40 : 0)) / scale) + ox,
            "y": Int(((1 - b.maxY) * H - (scale > 1 ? 40 : 0)) / scale) + oy,
            "w": Int(b.width * W / scale), "h": Int(b.height * H / scale),
        ])
    }
    let data = try! JSONSerialization.data(withJSONObject: out)
    return String(data: data, encoding: .utf8)!
}

let args = CommandLine.arguments
if args.count == 2 && args[1] == "--serve" {
    setvbuf(stdout, nil, _IOLBF, 0)
    print("READY")
    fflush(stdout)
    while let line = readLine() {
        autoreleasepool {
            var parts = line.components(separatedBy: "\t")
            let id = parts.removeFirst()
            let region = parts.count == 5 ? parts[1...4].compactMap { Int($0) } : nil
            print(id + "\t" + (parts.isEmpty ? "ERR" : (recognize(parts[0], region) ?? "ERR")))
            fflush(stdout)
        }
    }
    exit(0)
}
guard args.count >= 2 else { print("[]"); exit(1) }
var region: [Int]? = nil
if args.count >= 6 {
    region = args[2...5].compactMap { Int($0) }
    if region!.count != 4 { region = nil }
}
guard let json = recognize(args[1], region) else { print("[]"); exit(1) }
print(json)
