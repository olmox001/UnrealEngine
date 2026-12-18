// Read back Unreal's own offscreen screenshot, NOT the desktop.
// For the fixed camera in StandaloneFixture.py. Dark occluded faces are
// expected here: the fixture has one directional light and no skylight.
import AppKit
import Darwin

func fail(_ reason: String) -> Never {
    FileHandle.standardError.write(Data(("STANDALONE_IMAGE_FAIL " + reason + "\n").utf8))
    exit(1)
}
let args = CommandLine.arguments
guard args.count >= 2 else { fail("usage: swift ValidateStandalone.swift <RuntimeV8.png> [other frames]") }
typealias Color = (r:Double,g:Double,b:Double)
func luma(_ c: Color) -> Double { 0.2126*c.r + 0.7152*c.g + 0.0722*c.b }
var baseline = [Double]()
for path in args.dropFirst() {
    guard let bytes = try? Data(contentsOf: URL(fileURLWithPath:path)),
          let bitmap = NSBitmapImageRep(data: bytes), bitmap.pixelsWide == 1280, bitmap.pixelsHigh == 720 else {
        fail("missing or invalid 1280x720 frame: \(path)")
    }
    func rgb(_ x:Int, _ y:Int) -> Color {
        guard let c = bitmap.colorAt(x:x, y:y)?.usingColorSpace(.deviceRGB) else { fail("unreadable pixel") }
        return (Double(c.redComponent),Double(c.greenComponent),Double(c.blueComponent))
    }
    func mean(_ xs:Range<Int>,_ ys:Range<Int>) -> Color {
        var r=0.0, g=0.0, b=0.0
        for y in ys { for x in xs { let c=rgb(x,y);r+=c.r;g+=c.g;b+=c.b } }
        let count = Double(xs.count * ys.count)
        return (r/count,g/count,b/count)
    }
    let top = mean(621..<661,258..<270)
    let sides = [mean(400..<448,316..<339),mean(740..<778,294..<309)].map(luma)
    let shadows = [mean(342..<391,480..<511),mean(583..<625,453..<491),mean(734..<774,379..<399)].map(luma)
    let ground = luma(mean(846..<940,460..<527))
    let sky = luma(mean(450..<820,110..<176))
    print("STANDALONE_IMAGE \(URL(fileURLWithPath:path).lastPathComponent) top=\(top) sides=\(sides) shadows=\(shadows) floor=\(ground) sky=\(sky)")
    guard sky < 0.02, ground > 0.08, ground < 0.55, top.b > 0.35,
          top.b > top.r + 0.10, top.b > top.g, sides.allSatisfy({ $0 > 0.05 && $0 < 0.45 }),
          shadows.allSatisfy({ $0 < ground * 0.45 }) else { fail("missing blue top, cubes, floor, sky or projected shadows: \(path)") }
    var samples = [Double]()
    for y in stride(from:0, to:720, by:4) {
        for x in stride(from:0, to:1280, by:4) { samples.append(luma(rgb(x,y))) }
    }
    if baseline.isEmpty { baseline = samples }
    else {
        let delta = zip(baseline,samples).reduce(0.0){ $0 + abs($1.0 - $1.1) } / Double(samples.count)
        print("STANDALONE_IMAGE delta_from_first=\(delta)")
        guard delta < 0.01 else { fail("unexpected cross-build image variation") }
    }
}
print("STANDALONE_IMAGE_PASS")
