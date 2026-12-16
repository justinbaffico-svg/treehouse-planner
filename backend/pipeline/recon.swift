// Frames (+ optional keep-masks) -> textured mesh, camera poses and point cloud,
// using Apple's Object Capture (PhotogrammetrySession). Runs on Apple Silicon.
//
// Usage: recon <frames-dir> <out-dir> [--masks <dir>] [--detail preview|reduced|medium|full]
//
// Writes into <out-dir>: baked_mesh*.obj/.mtl/textures, poses.json, points.ply
import CoreGraphics
import CoreVideo
import Foundation
import ImageIO
import RealityKit

setvbuf(stdout, nil, _IOLBF, 0)

func fail(_ message: String) -> Never {
    print("ERROR: \(message)")
    exit(1)
}

var positional: [String] = []
var masksDir: URL?
var detailName = "medium"
var it = CommandLine.arguments.dropFirst().makeIterator()
while let arg = it.next() {
    switch arg {
    case "--masks": masksDir = it.next().map { URL(fileURLWithPath: $0, isDirectory: true) }
    case "--detail": detailName = it.next() ?? detailName
    default: positional.append(arg)
    }
}
guard positional.count == 2 else { fail("usage: recon <frames-dir> <out-dir> [--masks <dir>] [--detail <level>]") }
let framesDir = URL(fileURLWithPath: positional[0], isDirectory: true)
let outDir = URL(fileURLWithPath: positional[1], isDirectory: true)
try? FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)

let detail: PhotogrammetrySession.Request.Detail
switch detailName {
case "preview": detail = .preview
case "reduced": detail = .reduced
case "full": detail = .full
default: detail = .medium
}

guard PhotogrammetrySession.isSupported else { fail("Object Capture is not supported on this machine") }

let frameURLs = ((try? FileManager.default.contentsOfDirectory(at: framesDir, includingPropertiesForKeys: nil)) ?? [])
    .filter { ["jpg", "jpeg", "png", "heic"].contains($0.pathExtension.lowercased()) }
    .sorted { $0.lastPathComponent < $1.lastPathComponent }
guard frameURLs.count >= 10 else { fail("need at least 10 frames, found \(frameURLs.count)") }

func loadCGImage(_ url: URL) -> CGImage? {
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(src, 0, nil)
}

func pixelBuffer(from image: CGImage, gray: Bool) -> CVPixelBuffer? {
    let format = gray ? kCVPixelFormatType_OneComponent8 : kCVPixelFormatType_32BGRA
    let attrs: [CFString: Any] = [kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary]
    var buffer: CVPixelBuffer?
    CVPixelBufferCreate(kCFAllocatorDefault, image.width, image.height, format, attrs as CFDictionary, &buffer)
    guard let buffer else { return nil }
    CVPixelBufferLockBaseAddress(buffer, [])
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    let space = gray ? CGColorSpaceCreateDeviceGray() : CGColorSpaceCreateDeviceRGB()
    let info = gray
        ? CGImageAlphaInfo.none.rawValue
        : CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
    guard let ctx = CGContext(
        data: CVPixelBufferGetBaseAddress(buffer), width: image.width, height: image.height,
        bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer), space: space, bitmapInfo: info)
    else { return nil }
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
    return buffer
}

// Samples are built lazily so only a few frames are in memory at a time.
let samples = frameURLs.enumerated().lazy.compactMap { (index, url) -> PhotogrammetrySample? in
    guard let image = loadCGImage(url), let buffer = pixelBuffer(from: image, gray: false) else {
        print("skipping unreadable frame \(url.lastPathComponent)")
        return nil
    }
    var sample = PhotogrammetrySample(id: index, image: buffer)
    if let masksDir {
        let maskURL = masksDir.appendingPathComponent(url.deletingPathExtension().lastPathComponent + ".png")
        if let mask = loadCGImage(maskURL), let maskBuffer = pixelBuffer(from: mask, gray: true) {
            sample.objectMask = maskBuffer
        }
    }
    return sample
}

var config = PhotogrammetrySession.Configuration()
config.sampleOrdering = .sequential       // video frames arrive in capture order
config.featureSensitivity = .high         // bark is low-contrast
config.isObjectMaskingEnabled = masksDir != nil
config.ignoreBoundingBox = true           // keep the whole yard, not an auto-cropped box

let session: PhotogrammetrySession
do {
    session = try PhotogrammetrySession(input: samples, configuration: config)
} catch {
    fail("could not create session: \(error)")
}

func writePoses(_ poses: PhotogrammetrySession.Poses) {
    let rows: [[String: Any]] = poses.posesBySample.keys.sorted().map { id in
        let p = poses.posesBySample[id]!
        let q = p.rotation.vector
        return [
            "id": id,
            "file": id < frameURLs.count ? frameURLs[id].lastPathComponent : "",
            "t": [p.translation.x, p.translation.y, p.translation.z],
            "q": [q.x, q.y, q.z, q.w],
        ]
    }
    if let data = try? JSONSerialization.data(withJSONObject: rows) {
        try? data.write(to: outDir.appendingPathComponent("poses.json"))
    }
    print("poses written: \(rows.count) of \(frameURLs.count) frames")
}

func writePointCloud(_ cloud: PhotogrammetrySession.PointCloud) {
    var data = Data()
    let header = "ply\nformat binary_little_endian 1.0\nelement vertex \(cloud.points.count)\n"
        + "property float x\nproperty float y\nproperty float z\n"
        + "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
    data.append(header.data(using: .ascii)!)
    data.reserveCapacity(data.count + cloud.points.count * 15)
    for point in cloud.points {
        var xyz = [point.position.x, point.position.y, point.position.z]
        xyz.withUnsafeMutableBytes { data.append(contentsOf: $0) }
        data.append(contentsOf: [point.color.x, point.color.y, point.color.z])
    }
    try? data.write(to: outDir.appendingPathComponent("points.ply"))
    print("point cloud written: \(cloud.points.count) points")
}

let started = Date()
var hadError = false
Task {
    do {
        var lastPct = -1
        for try await event in session.outputs {
            switch event {
            case .requestProgress(let request, let fraction):
                guard case .modelFile = request else { break }
                let pct = Int(fraction * 100)
                if pct != lastPct {
                    lastPct = pct
                    print("progress \(pct)")
                }
            case .requestComplete(_, let result):
                switch result {
                case .modelFile(let url): print("model written: \(url.path)")
                case .poses(let poses): writePoses(poses)
                case .pointCloud(let cloud): writePointCloud(cloud)
                default: break
                }
            case .requestError(let request, let error):
                hadError = true
                print("ERROR: request \(request) failed: \(error)")
            case .invalidSample(let id, let reason):
                print("invalid sample \(id): \(reason)")
            case .processingComplete:
                print(String(format: "done in %.0fs", Date().timeIntervalSince(started)))
                exit(hadError ? 1 : 0)
            case .processingCancelled:
                fail("cancelled")
            default:
                break
            }
        }
    } catch {
        fail("\(error)")
    }
}

do {
    try session.process(requests: [
        .poses,
        .pointCloud,
        .modelFile(url: outDir, detail: detail),
    ])
} catch {
    fail("could not start processing: \(error)")
}

RunLoop.main.run()
