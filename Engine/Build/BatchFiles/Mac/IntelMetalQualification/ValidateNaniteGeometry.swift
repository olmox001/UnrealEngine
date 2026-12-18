// Validate the isolated geometry fixture, never a project or desktop screenshot.
// This is an image gate only; qualification also requires a GPU resource readback.
import AppKit
import Darwin

func fail(_ reason: String) -> Never {
    FileHandle.standardError.write(Data(("NANITE_IMAGE_FAIL " + reason + "\n").utf8))
    exit(1)
}
guard CommandLine.arguments.count == 2 else { fail("usage: swift ValidateNaniteGeometry.swift <capture-directory>") }
let dir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let roiX = 380..<900, roiY = 178..<542
let names = ["nanite_fallback", "nanite_reduced_fallback", "nanite_lit", "nanite_reduced_active"]
var frames = [[Double]]()
for name in names {
    guard let bytes = try? Data(contentsOf: dir.appendingPathComponent(name+".png")),
          let bitmap = NSBitmapImageRep(data: bytes), bitmap.pixelsWide == 1280, bitmap.pixelsHigh == 720 else {
        fail("missing or invalid 1280x720 image: \(name)")
    }
    var samples = [Double](), outside = 0
    for y in stride(from: 0, to: 720, by: 2) {
        for x in stride(from: 0, to: 1280, by: 2) {
            guard let c = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { fail("could not read pixel") }
            let luminance = 0.2126*Double(c.redComponent)+0.7152*Double(c.greenComponent)+0.0722*Double(c.blueComponent)
            if roiX.contains(x) && roiY.contains(y) { samples.append(luminance) }
            else if luminance > 0.05 { outside += 1 }
        }
    }
    let foreground = samples.filter { $0 > 0.05 }.count
    print("NANITE_IMAGE \(name) visible=\(foreground)/\(samples.count) outside=\(outside)")
    guard foreground > samples.count/20, foreground < samples.count/2, outside < 100 else {
        fail("empty, occluded or misframed torus: \(name)")
    }
    frames.append(samples)
}
func difference(_ a: Int, _ b: Int) -> Double {
    var distance = 0.0
    for i in frames[a].indices { distance += abs(frames[a][i] - frames[b][i]) }
    return distance / Double(frames[a].count)
}
let fallbackChange = difference(0,1), activeChange = difference(2,3)
let activeVsReduced = difference(3,1), activeVsFull = difference(3,0)
print("NANITE_IMAGE reduced_minus_full=\(fallbackChange) active_delta=\(activeChange) active_vs_reduced=\(activeVsReduced) active_vs_full=\(activeVsFull)")
guard fallbackChange > 0.002, activeChange < 0.5*fallbackChange, activeVsReduced > 0.5*fallbackChange, activeVsFull < activeVsReduced else {
    fail("ambiguity between active geometry and fallback")
}
print("NANITE_IMAGE_COMPARISON_PASS (GPU readback still required)")
