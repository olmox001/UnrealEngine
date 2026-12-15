import AppKit
guard CommandLine.arguments.count == 3 else {fatalError("Usage: swift CompareOffscreenReflection.swift on.png off.png")}
func load(_ p:String)->NSBitmapImageRep {
    guard let d=try? Data(contentsOf:URL(fileURLWithPath:p)), let b=NSBitmapImageRep(data:d) else {fatalError("Invalid image "+p)}
    precondition(b.pixelsWide==1280 && b.pixelsHigh==720)
    return b
}
let on=load(CommandLine.arguments[1]),off=load(CommandLine.arguments[2])
func average(_ b:NSBitmapImageRep,_ xs:Range<Int>,_ ys:Range<Int>)->SIMD3<Double>{
    var sum=SIMD3<Double>(repeating:0),n=0.0
    for y in stride(from:ys.lowerBound,to:ys.upperBound,by:4) {
        for x in stride(from:xs.lowerBound,to:xs.upperBound,by:4) {
            let c=b.colorAt(x:x,y:y)!.usingColorSpace(.deviceRGB)!
            sum += SIMD3<Double>(Double(c.redComponent),Double(c.greenComponent),Double(c.blueComponent));n+=1
        }
    }
    return sum/n
}
// Interior of the reflected source, well away from its silhouette.
let centerOn=average(on,550..<730,315..<395)
let centerOff=average(off,550..<730,315..<395)
// Adjacent mirror areas outside the reflection and a floor control region.
let edgeOn=average(on,400..<480,315..<395)
let edgeOff=average(off,400..<480,315..<395)
let floorOn=average(on,550..<730,600..<660)
let floorOff=average(off,550..<730,600..<660)
print("REFLECTION_ROI center_on=\(centerOn) center_off=\(centerOff) edge_on=\(edgeOn) edge_off=\(edgeOff) floor_on=\(floorOn) floor_off=\(floorOff)")
precondition(centerOn.y-centerOff.y>0.25,"No source-shaped reflection contrast")
precondition(centerOn.y-edgeOn.y>0.25,"Reflected source not spatially separated")
precondition(abs(floorOn.x-floorOff.x)<0.12,"Floor control changed unexpectedly")
print("OFFSCREEN_REFLECTION_IMAGE_PASS")
