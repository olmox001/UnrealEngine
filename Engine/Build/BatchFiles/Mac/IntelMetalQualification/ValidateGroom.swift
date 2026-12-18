// Read-only comparison of the real MetaHumanGroomGate images. This validates
// localized visibility of an authored groom, not strand geometry or simulation.
import AppKit
import Darwin

func fail(_ why:String) -> Never {
    FileHandle.standardError.write(Data(("GROOM_IMAGE_FAIL "+why+"\n").utf8))
    exit(1)
}
let args=CommandLine.arguments
guard args.count==2 || (args.count==3 && ["--assembly","--movement"].contains(args[2])) else { fail("usage: swift ValidateGroom.swift <capture-directory> [--assembly | --movement]") }
let dir=URL(fileURLWithPath:args[1],isDirectory:true)
guard let json=try? Data(contentsOf:dir.appendingPathComponent("results.json")),
      let report=(try? JSONSerialization.jsonObject(with:json)) as? [String:Any],
      report["probe_failure"]==nil else {fail("missing report or invalid live probe")}
func loadFrame(_ id:String) -> NSBitmapImageRep {
    guard let bytes=try? Data(contentsOf:dir.appendingPathComponent(id+".png")),
          (report["capture_"+id] as? Int)==bytes.count,
          let b=NSBitmapImageRep(data:bytes), b.pixelsWide==1280, b.pixelsHigh==720
    else { fail("missing, incomplete or mis-sized frame "+id) }
    return b
}
func luminances(_ b:NSBitmapImageRep,_ xs:Range<Int>,_ ys:Range<Int>) -> [Double] {
    var values=[Double]()
    for y in stride(from:ys.lowerBound,to:ys.upperBound,by:2) {
        for x in stride(from:xs.lowerBound,to:xs.upperBound,by:2) {
            guard let c=b.colorAt(x:x,y:y)?.usingColorSpace(.deviceRGB) else { fail("pixel decode") }
            values.append(0.2126*Double(c.redComponent)+0.7152*Double(c.greenComponent)+0.0722*Double(c.blueComponent))
        }
    }
    return values
}
func average(_ values:[Double])->Double { values.reduce(0,+)/Double(values.count) }
func compare(_ frame:NSBitmapImageRep,_ name:String,_ baseline:NSBitmapImageRep) {
    let a=luminances(frame,514..<766,188..<320)
    let b=luminances(baseline,514..<766,188..<320)
    let f=luminances(frame,560..<720,379..<493)
    let g=luminances(baseline,560..<720,379..<493)
    let crown=luminances(frame,570..<710,170..<198)
    let litTop=crown.filter{$0>0.035}.count
    let upper=luminances(frame,570..<710,108..<154)
    let lifted=upper.filter{$0>0.035}.count
    let eyes=luminances(frame,546..<732,343..<400)
    let refEyes=luminances(baseline,546..<732,343..<400)
    let blocked=zip(eyes,refEyes).filter{abs($0-$1)>0.12}.count
    print("GROOM_METRICS \(name) crown=\(litTop)/\(crown.count) shifted=\(lifted)/\(upper.count) eyes=\(blocked)/\(eyes.count)")
    // A black groom against a black background or a shifted scalp can pass a
    // raw difference score. Require texture above the hairline, no floating
    // silhouette above it and nearly identical eyes on the same actor.
    guard litTop>crown.count/5, lifted<upper.count/100, blocked<eyes.count/50 else {
        fail("unreadable crown, floating hair or covered eyes in "+name)
    }
    let foreground=zip(a,b).filter{ abs($0-$1)>0.12 }.count
    let changedFace=zip(f,g).filter{ abs($0-$1)>0.12 }.count
    let meanDelta=average(zip(a,b).map{abs($0-$1)})
    let meanFaceDelta=average(zip(f,g).map{abs($0-$1)})
    print("GROOM_IMAGE \(name) hair_delta=\(meanDelta) changed=\(foreground)/\(a.count) face_delta=\(meanFaceDelta) changed_face=\(changedFace)/\(f.count)")
    guard average(g)>0.15, average(f)>0.15, foreground > a.count/10, changedFace < f.count/8, meanDelta > max(0.04,meanFaceDelta*2) else {
        fail("missing groom control, face occluded or camera drift in "+name)
    }
}
func checkSide(_ profile:NSBitmapImageRep) {
    let side=luminances(profile,490..<662,197..<265)
    let lit=side.filter{ $0>0.065 }.count
    let mean=average(side)
    let rms=sqrt(average(side.map{($0-mean)*($0-mean)}))
    print("GROOM_IMAGE side_lit=\(lit)/\(side.count) contrast=\(rms)")
    guard lit>side.count/5, rms>0.018 else {fail("unreadable side profile")}
}
if args.count==3 && args[2]=="--movement" {
    guard report["failure"]==nil, report["partial_run"]==nil,
          (report["sequence_complete"] as? Bool)==true,
          (report["close_requested"] as? Bool)==true,
          (report["initial_swap"] as? Int)==0,
          let actor=report["actor_path"] as? String, actor.contains("BP_GroomCharacter_C"),
          let inventory=report["initial_inventory"] as? [String:Any],
          let config=inventory["cvars"] as? [String:Any],
          (config["r.HairStrands.Cards"] as? Int)==1, (config["r.HairStrands.Strands"] as? Int)==0,
          let components=inventory["components"] as? [[String:Any]],
          components.contains(where: { ($0["asset"] as? String)?.contains("Hair_S_Casual")==true &&
              ($0["binding"] as? String)?.contains("Hair_S_Casual_Binding")==true &&
              ($0["visible"] as? Bool)==true })
    else {fail("incomplete movement test, actor or binding")}
    for id in ["begin_initial","begin_initial_side","begin_moved","begin_back","without_front_moved","without_front_base"] {
        let expected=id.hasSuffix("_moved") ? "20.000000" : "10.000000"
        guard (report["actor_"+id] as? String)==actor,
              (report["hair_enabled_"+id] as? Bool) == (!id.hasPrefix("without_")),
              let pose=report["pose_"+id] as? [String:Any],
              (pose["swap"] as? Int)==0,
              let location=pose["location"] as? String, location.contains("z: "+expected)
        else {fail("wrong actor, visibility, swap or location in "+id)}
    }
    let basis=loadFrame("without_front_base")
    compare(loadFrame("begin_initial"),"initial",basis)
    checkSide(loadFrame("begin_initial_side"))
    compare(loadFrame("begin_moved"),"moved",loadFrame("without_front_moved"))
    compare(loadFrame("begin_back"),"back",basis)
    print("GROOM_MOVEMENT_PASS cards_enabled=true strands_disabled=true simulation_unverified")
    exit(0)
}
guard (report["source_rig_and_highres"] as? Bool)==true,
      let policy=report["preview_policy"] as? [String:Any],
      let cards=policy["cards"] as? Bool,
      let grooms=report["groom_components"] as? [[String:Any]],
      grooms.contains(where:{ ($0["asset"] as? String)?.contains("Hair_S_Casual")==true &&
          ($0["binding"] as? String)?.isEmpty==false && ($0["cards"] as? Bool)==cards })
else { fail("missing rig, textures, selected groom, binding or profile readback") }
let baseline=loadFrame("groom_without_front")
let preview=loadFrame("groom_front")
let profile=loadFrame("groom_side")
compare(preview,"preview",baseline)
checkSide(profile)
guard let actor=report["actor_groom_front"] as? String,
      (report["actor_groom_side"] as? String)==actor, (report["actor_groom_without_front"] as? String)==actor,
      (report["hair_enabled_groom_front"] as? Bool)==true, (report["hair_enabled_groom_side"] as? Bool)==true,
      (report["hair_enabled_groom_without_front"] as? Bool)==false,
      (report["close_requested"] as? Bool)==true, report["failure"]==nil
else {fail("preview actor, visibility or clean exit not verified")}
if args.count==3 {
    guard report["failure"]==nil, report["partial_run"]==nil,
          (report["capture_sequence_completed"] as? Bool)==true,
          (report["assembled_assets"] as? Int ?? 0)>0,
          (report["assembled_blueprint"] as? String)?.contains("BP_GroomCharacter")==true,
          let components=report["assembled_grooms"] as? [[String:Any]],
          components.contains(where: { ($0["asset"] as? String)?.contains("Hair_S_Casual")==true &&
              ($0["binding"] as? String)?.contains("None")==false })
    else { fail("assembly, Blueprint or groom binding not verified") }
    guard let rig=report["rig_after_save"] as? [String:Any],
          (rig["total"] as? Int)==1450,
          (rig["missing"] as? [Any])?.isEmpty==true,
          (rig["extra"] as? [Any])?.isEmpty==true,
          let actor=report["actor_assembled_groom"] as? String, actor.contains("BP_GroomCharacter_C"),
          (report["actor_assembled_without_front"] as? String)==actor,
          (report["actor_assembled_groom_side"] as? String)==actor,
          (report["hair_enabled_assembled_groom"] as? Bool)==true,
          (report["hair_enabled_assembled_without_front"] as? Bool)==false,
          (report["hair_enabled_assembled_groom_side"] as? Bool)==true
    else { fail("missing rig or same-actor hair controls") }
    compare(loadFrame("assembled_groom"),"assembled",loadFrame("assembled_without_front"))
    checkSide(loadFrame("assembled_groom_side"))
}
print("GROOM_IMAGE_PASS cards_requested=\(cards) assembly_checked=\(args.count==3) geometry_and_simulation_unverified")
