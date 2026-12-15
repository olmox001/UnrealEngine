"""Run only in the isolated NaniteGate project; never in a production level."""
import math, json, pathlib, time, traceback
import unreal
OUT=pathlib.Path(unreal.Paths.project_saved_dir())/"NaniteGate"
OUT.mkdir(parents=True,exist_ok=True)
assert pathlib.Path(unreal.Paths.project_dir()).resolve().name=="NaniteGate"
state={"phase":"setup","at":time.monotonic()+15}
results={}
def mark(k,v=True):
    results[k]=v
    p=OUT/"results.tmp"
    p.write_text(json.dumps(results,indent=2,default=str))
    p.replace(OUT/"results.json")
    unreal.log(f"NANITE_GATE {k}={v}")
def require(c,msg):
    if not c:raise RuntimeError(msg)
def nxt(phase,seconds):
    state.update(phase=phase,at=time.monotonic()+seconds)
def cmd(world,c):unreal.SystemLibrary.execute_console_command(world,c)
def capture(n):
    p=OUT/(n+".png")
    require(not p.exists(),"stale screenshot "+n)
    unreal.AutomationLibrary.take_high_res_screenshot(1280,720,str(p))
def make_obj(p):
    # Closed, corrugated torus: 256 x 128 quads, two triangles per quad.
    nu,nv=256,128
    with p.open("w") as f:
        f.write("o QualificationTorus\ns 1\n")
        for i in range(nu):
            u=2*math.pi*i/nu
            for j in range(nv):
                v=2*math.pi*j/nv
                minor=42+4*math.cos(24*u)*math.cos(7*v)
                r=110+minor*math.cos(v)
                f.write(f"v {r*math.cos(u):.8f} {r*math.sin(u):.8f} {minor*math.sin(v):.8f}\n")
        for i in range(nu):
            for j in range(nv):
                a=i*nv+j+1;b=((i+1)%nu)*nv+j+1
                c=((i+1)%nu)*nv+(j+1)%nv+1;d=i*nv+(j+1)%nv+1
                f.write(f"f {a} {b} {c}\nf {a} {c} {d}\n")
    return 2*nu*nv
def tick(dt):
    if time.monotonic()<state["at"]:return
    try:
        ed=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        ac=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        lv=unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        world=ed.get_editor_world()
        phase=state["phase"]
        if phase=="setup":
            require(lv.new_level("/Game/NaniteGate/QualificationMap"),"new isolated map")
            world=ed.get_editor_world()
            obj=OUT/"QualificationTorus.obj"
            mark("source_triangles",make_obj(obj))
            task=unreal.AssetImportTask()
            task.set_editor_property("filename",str(obj))
            task.set_editor_property("destination_path","/Game/NaniteGate")
            task.set_editor_property("automated",True)
            task.set_editor_property("save",True)
            task.set_editor_property("replace_existing",False)
            unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
            meshes=[x for x in task.get_objects() if isinstance(x,unreal.StaticMesh)]
            require(len(meshes)==1,"one imported mesh required")
            mesh=meshes[0]
            ss=unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
            s=ss.get_nanite_settings(mesh)
            s.set_editor_property("enabled",True)
            s.set_editor_property("fallback_target",unreal.NaniteFallbackTarget.PERCENT_TRIANGLES)
            s.set_editor_property("fallback_percent_triangles",0.02)
            s.set_editor_property("generate_fallback",unreal.NaniteGenerateFallback.ENABLED)
            ss.set_nanite_settings(mesh,s,True)
            require(ss.get_nanite_settings(mesh).get_editor_property("enabled"),"Nanite asset setting failed")
            require(unreal.EditorAssetLibrary.save_loaded_asset(mesh,False),"mesh save")
            actor=ac.spawn_actor_from_class(unreal.StaticMeshActor,unreal.Vector(0,0,180))
            require(actor,"mesh actor")
            actor.static_mesh_component.set_static_mesh(mesh)
            actor.set_actor_label("NaniteQualificationTorus")
            sun=ac.spawn_actor_from_class(unreal.DirectionalLight,unreal.Vector(0,0,500),unreal.Rotator(-40,-35,0))
            sun.get_component_by_class(unreal.DirectionalLightComponent).set_intensity(3.0)
            fill=ac.spawn_actor_from_class(unreal.PointLight,unreal.Vector(0,-150,350))
            fill.get_component_by_class(unreal.PointLightComponent).set_intensity(500.0)
            p=unreal.Vector(330,-430,440);target=unreal.Vector(0,0,180)
            ed.set_level_viewport_camera_info(p,unreal.MathLibrary.find_look_at_rotation(p,target))
            mark("asset",mesh.get_path_name())
            mark("fallback_lod0_vertices",ss.get_number_verts(mesh,0))
            mark("cvars",{n:unreal.SystemLibrary.get_console_variable_int_value(n) for n in ("r.Nanite","r.Nanite.ProjectEnabled","r.Nanite.FastVisBufferClear","r.Nanite.AsyncRasterization")})
            require(results["cvars"]["r.Nanite"]==1 and results["cvars"]["r.Nanite.ProjectEnabled"]==1,"Nanite disabled")
            nxt("lit",45)
        elif phase=="lit":
            capture("nanite_lit")
            nxt("triangles",8)
        elif phase=="triangles":
            require((OUT/"nanite_lit.png").is_file(),"lit screenshot")
            cmd(world,"r.Nanite.Visualize Triangles")
            nxt("triangles_capture",15)
        elif phase=="triangles_capture":
            capture("nanite_triangles")
            nxt("fallback",8)
        elif phase=="fallback":
            require((OUT/"nanite_triangles.png").is_file(),"triangle screenshot")
            cmd(world,"r.Nanite.Visualize off")
            cmd(world,"r.Nanite 0")
            nxt("fallback_capture",20)
        elif phase=="fallback_capture":
            capture("nanite_fallback")
            nxt("finish",8)
        elif phase=="finish":
            require((OUT/"nanite_fallback.png").is_file(),"fallback screenshot")
            cmd(world,"r.Nanite 1")
            mark("captures",[p.name for p in OUT.glob("*.png")])
            # This marker proves capture execution only, not Nanite correctness.
            mark("capture_sequence_completed")
            unreal.unregister_slate_post_tick_callback(handle)
    except Exception:
        mark("failure",traceback.format_exc())
        unreal.unregister_slate_post_tick_callback(handle)
mark("registered")
handle=unreal.register_slate_post_tick_callback(tick)
