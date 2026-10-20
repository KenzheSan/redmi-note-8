// OCR helper: prints JSON [{"t": text, "c": confidence, "x","y","w","h"}] in pixel coords (top-left origin).
// Usage: ocr <image.png> [x y w h]   (optional crop region)
import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count >= 2,
      let img = NSImage(contentsOfFile: args[1]),
      var cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    print("[]"); exit(1)
}

var ox = 0, oy = 0
if args.count >= 6, let x = Int(args[2]), let y = Int(args[3]), let w = Int(args[4]), let h = Int(args[5]),
   let cropped = cg.cropping(to: CGRect(x: x, y: y, width: w, height: h)) {
    cg = cropped; ox = x; oy = y
}
// Upscale small crops: Vision reads single large glyphs much more reliably.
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
print(String(data: data, encoding: .utf8)!)
