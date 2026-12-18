"""Read the actual RigVM graph and run independent backwards/forwards mouth solves.

The caller supplies the real Epic reference. This script never modifies or saves
it; all control values are set on fresh transient instances of the rig.
"""
import collections
import math
import unreal

def graph_links(rig):
    counts={}
    edges=[]
    for graph in rig.get_all_models():
        links=graph.get_links()
        name=graph.get_name()
        counts[name]=len(links)
        for link in links:
            source=link.get_source_pin()
            target=link.get_target_pin()
            if not (source and target):
                raise RuntimeError("unresolved pin in "+link.get_path_name())
            edges.append((source.get_pin_path(),target.get_pin_path()))
    return counts,collections.Counter(edges)

def topology(rig,reference_edges):
    counts,actual=graph_links(rig)
    expected=collections.Counter(reference_edges)
    return dict(graphs=counts,total=sum(actual.values()),missing=sorted((expected-actual).elements()),
                extra=sorted((actual-expected).elements()),status=str(rig.status),path=rig.get_path_name())

def require_topology(rig,reference_edges):
    audit=topology(rig,reference_edges)
    if audit["missing"] or audit["extra"] or "BS_UP_TO_DATE" not in audit["status"]:
        raise RuntimeError("rig graph not verified: "+str(audit)[:600])
    return audit

def mouth_proof(rig):
    """X = mouthLeft - mouthRight, Y = mouthUp - mouthDown in the stock face board."""
    host=rig.create_control_rig()
    events=[str(e) for e in host.get_supported_events()]
    assert "Backwards Solve" in events and "Forwards Solve" in events,events
    assert host.execute("Forwards Solve"),"initialization"
    h=host.get_hierarchy()
    cs={str(k.name):k for k in h.get_controls()}
    curves={str(k.name):k for k in h.get_curves()}
    key=cs["CTRL_C_mouth"]
    inputs=[curves["CTRL_expressions_mouth"+s] for s in ("Left","Right","Up","Down")]
    def close(a,b):
        return len(a)==len(b) and all(math.isclose(x,y,abs_tol=2e-4) for x,y in zip(a,b))
    cases=[]
    for values in ((0.,0.,0.,0.),(.375,0.,.125,0.),(0.,.5,0.,.25),(.125,.375,.5,.125),(0.,0.,0.,0.)):
        for k,v in zip(inputs,values):
            h.set_curve_value(k,v,False)
        before=[float(h.get_curve_value(k)) for k in inputs]
        assert close(before,values),(before,values)
        assert host.execute("Backwards Solve"),"backwards solve"
        xy=unreal.RigHierarchy.get_vector2d_from_control_value(h.get_control_value(key))
        actual=[float(xy.x),float(xy.y)]
        target=[values[0]-values[1],values[2]-values[3]]
        assert host.execute("Forwards Solve"),"forwards solve"
        forward=[float(h.get_curve_value(k)) for k in inputs]
        roundtrip=[forward[0]-forward[1],forward[2]-forward[3]]
        cases.append(dict(curves=before,expected=target,control=actual,forward=forward,
                          x_pass=close(actual[:1],target[:1]),y_pass=close(actual[1:],target[1:]),
                          backwards=close(actual,target),roundtrip=close(roundtrip,target)))
    return dict(events=events,controls=len(cs),curves=len(curves),checks=cases,
                passed=all(c["backwards"] and c["roundtrip"] for c in cases))

def verify_recompile(rig,reference_edges):
    before=topology(rig,reference_edges)
    assert not before["missing"] and not before["extra"],before
    rig.recompile_vm()
    unreal.BlueprintEditorLibrary.compile_blueprint(rig)
    after=require_topology(rig,reference_edges)
    mouth=mouth_proof(rig)
    return dict(before=before,after=after,mouth=mouth)

def qualification():
    import pathlib, json, os, time, traceback
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    project=pathlib.Path(unreal.Paths.project_dir()).resolve()
    if project.name!="RigVMProbe" or json.loads((project/"RigVMProbe.uproject").read_text()).get("Description")!="Disposable RigVM duplication regression":
        raise RuntimeError("Only the disposable RigVMProbe fixture is allowed")
    run=os.environ.get("UE_RIG_VM_TEST") or time.strftime("Run%Y%m%d%H%M%S")
    assert run.isascii() and run.isalnum()
    base=project/"Saved"/"FaceRigRegression"
    out=base/run
    out.mkdir(parents=True,exist_ok=False)
    root="/Game/RigControl/"+run
    assert not (project/"Content"/"RigControl"/run).exists()
    source_path="/MetaHumanCharacter/Face/Face_ControlBoard_CtrlRig.Face_ControlBoard_CtrlRig"
    assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    log={"run":run,"pid":os.getpid(),"passed":False}
    def flush():
        tmp=out/"report.tmp"
        tmp.write_text(json.dumps(log,indent=2,default=str))
        tmp.replace(out/"report.json")
    def duplicate(src,name):
        dest=root+"/"+name+"/Face_ControlBoard_CtrlRig"
        assert not assets.does_asset_exist(dest)
        result=assets.duplicate_loaded_asset(src,dest)
        assert result and result.get_path_name()==dest+".Face_ControlBoard_CtrlRig"
        return result
    try:
        registry=unreal.AssetRegistryHelpers.get_asset_registry()
        registry.scan_paths_synchronous(["/MetaHumanCharacter/Face"],True)
        source=unreal.load_object(None,source_path)
        assert source and source.get_path_name()==source_path
        _,reference=graph_links(source)
        assert sum(reference.values())==1450,"Unexpected source revision. Verify this is the qualified UE 5.9 face rig."
        log["source"]=require_topology(source,reference)
        log["source_mouth"]=mouth_proof(source)
        assert log["source_mouth"]["passed"],"stock rig functional mismatch"
        flush()
        previous=os.environ.get("UE_RIG_VM_REOPEN")
        if previous:
            assert previous.isascii() and previous.isalnum() and previous!=run
            prev=json.loads((base/previous/"report.json").read_text())
            assert prev["passed"] and prev["pid"]!=os.getpid() and prev["saved"]
            asset="/Game/RigControl/"+previous+"/withOrphan/Face_ControlBoard_CtrlRig.Face_ControlBoard_CtrlRig"
            obj=unreal.load_object(None,asset)
            assert obj and obj.get_path_name()==asset
            log["reopened"]=verify_recompile(obj,reference)
            assert log["reopened"]["mouth"]["passed"]
            assert not any(n.get_name().startswith("UnconnectedQualificationPin") for n in obj.get_default_model().get_nodes())
        else:
            obj=duplicate(source,"copy")
            log["copy"]=verify_recompile(obj,reference)
            assert log["copy"]["mouth"]["passed"]
            flush()
            graph=obj.get_default_model()
            ctrl=obj.get_controller(graph)
            for i in range(8):
                name="UnconnectedQualificationPin_"+str(i+1)
                orphan=ctrl.add_free_reroute_node("float",unreal.Name("None"),False,unreal.Name("None"),"0.000000",
                                                  unreal.Vector2D(-124.0,12.0+30*i),name,False)
                assert orphan and orphan.get_name()==name and len(orphan.get_pins())==1
                pin=orphan.get_pins()[0]
                assert len(pin.get_source_links())==len(pin.get_target_links())==0
            log["orphans_created"]=sum(n.get_name().startswith("UnconnectedQualificationPin") for n in graph.get_nodes())
            assert log["orphans_created"]==8
            control=duplicate(obj,"withOrphan")
            log["orphans_retained"]=sum(n.get_name().startswith("UnconnectedQualificationPin") for n in control.get_default_model().get_nodes())
            assert log["orphans_retained"]==0
            log["negative"]=verify_recompile(control,reference)
            assert log["negative"]["mouth"]["passed"]
            log["saved"]=bool(assets.save_loaded_assets([control],False))
            assert log["saved"] and (project/"Content"/"RigControl"/run/"withOrphan"/"Face_ControlBoard_CtrlRig.uasset").is_file()
            log["after_save"]=require_topology(control,reference)
        log["passed"]=True
    except Exception:
        log["failure"]=traceback.format_exc()
        raise
    finally:
        flush()
        print("UE_RIG_OUTCOME",log["passed"],str(out))

if __name__=="__main__":
    qualification()
