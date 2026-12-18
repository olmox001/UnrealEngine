"""Run only in the isolated NaniteGate project; never in a production level."""
import math, json, pathlib, time, traceback, os
import unreal
from NaniteRuntimeAudit import read_capabilities
project=pathlib.Path(unreal.Paths.project_dir()).resolve()
if project.name!="NaniteGate" or json.loads((project/"NaniteGate.uproject").read_text()).get("Description")!="Isolated Intel Metal Nanite validation":
    raise RuntimeError("Only the disposable NaniteGate fixture is allowed")
# Visualizers are deliberately last: retain the A/B evidence if debug shaders fail.
OUT=pathlib.Path(unreal.Paths.project_saved_dir())/"NaniteGateNative"/time.strftime("%Y%m%d-%H%M%S")
OUT.mkdir(parents=True,exist_ok=True)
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
def request_readback(world,folder,targets):
    # Epic GPU dump scoped to this test, without upload, explorer or unrelated uniform blocks.
    require(folder and not (OUT/folder).exists(),"stale GPU readback")
    for c in ("r.DumpGPU.Upload 0","r.DumpGPU.PassParameters 0","r.DumpGPU.Explore 0","r.DumpGPU.Buffer 2","r.DumpGPU.Texture 2","r.DumpGPU.Profile 0","r.DumpGPU.FrameCount 1","r.DumpGPU.ConsoleVariables 0","r.DumpGPU.EnableLogWrite 0","r.DumpGPU.MaxStagingSize 16","r.DumpGPU.Test.PrettifyResourceFileNames 1"):
        cmd(world,c)
    require(unreal.SystemLibrary.get_console_variable_int_value("r.DumpGPU.Upload")==0,"disable dump upload")
    cmd(world,"r.DumpGPU.Directory "+str(OUT.resolve()/folder))
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
    cmd(world,"DumpGPU -noexplorer -unified_filter="+"|".join("*@"+x for x in targets))
    mark("readback_"+folder,targets)
def compare_before_capture(world,name):
    if os.environ.get("UE_INTEL_GATE_COMPARE")!="1":return
    if name in ("nanite_lit","nanite_fallback","nanite_reduced_active"):
        targets=["*GBufferA*","*ShadingMask*","*RasterGroupIndirectArgs*","*ShadingBinScatterCounters*","*ShadingDispatchArgs*"]
    elif name in ("vsm_lit","classic_shadow"):
        targets=["*Shadow.Virtual.PageTable*","*Shadow.Virtual.PhysicalPageMetaData*",
                 "*Shadow.Virtual.PhysicalPageLists*","*Shadow.Virtual.PhysicalPagePool*",
                 "*ScreenShadowMask*","*ShadowMaskBits*","*Shadow.Virtual.PageRectBounds*"]
    else:return
    request_readback(world,"Compare_"+name,targets)
def capture(n):
    p=OUT/(n+".png")
    require(not p.exists(),"stale screenshot "+n)
    ed=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
    position,target=state["camera"]
    ed.set_level_viewport_camera_info(position,unreal.MathLibrary.find_look_at_rotation(position,target))
    mark("camera_"+n,str(ed.get_level_viewport_camera_info()))
    compare_before_capture(ed.get_editor_world(),n)
    task=unreal.AutomationLibrary.take_high_res_screenshot(1280,720,str(p),force_game_view=True)
    require(task and task.is_valid_task(),"screenshot task rejected "+n)
    state["capture"]=(task,p,time.monotonic()+300)
def capture_pending():
    capture_state=state.get("capture")
    if not capture_state:return False
    task,p,deadline=capture_state
    if task.is_task_done() and p.is_file():
        with p.open("rb") as f:
            if p.stat().st_size>=20:
                f.seek(-12,2)
                if f.read()==bytes.fromhex("0000000049454e44ae426082"):
                    state.pop("capture")
                    mark("capture_"+p.stem,{"bytes":p.stat().st_size})
                    return False
    require(time.monotonic()<deadline,"screenshot task timeout "+p.name)
    return True
def make_obj(p):
    # Periodic position/normal indices and independent UV seam indices.
    # Preserve the closed surface without collapsing UVs at either seam.
    nu,nv=256,128
    positions=[];normals=[];uvs=[]
    def cross(a,b):
        return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
    def sub(a,b):return tuple(x-y for x,y in zip(a,b))
    def dot(a,b):return sum(x*y for x,y in zip(a,b))
    for i in range(nu):
        u=2*math.pi*i/nu
        cu,su=math.cos(u),math.sin(u)
        for j in range(nv):
            v=2*math.pi*j/nv
            cv,sv=math.cos(v),math.sin(v)
            minor=42+4*math.cos(24*u)*math.cos(7*v)
            mu=-96*math.sin(24*u)*math.cos(7*v)
            mv=-28*math.cos(24*u)*math.sin(7*v)
            r=110+minor*cv
            ru=mu*cv;rv=mv*cv-minor*sv
            pos=(r*cu,r*su,minor*sv)
            du=(ru*cu-r*su,ru*su+r*cu,mu*sv)
            dv=(rv*cu,rv*su,mv*sv+minor*cv)
            n=cross(du,dv);length=math.sqrt(dot(n,n))
            require(length>1e-8,"singular analytic tangent basis")
            positions.append(pos);normals.append(tuple(x/length for x in n))
    for i in range(nu+1):
        for j in range(nv+1):uvs.append((i/nu,j/nv))
    def vi(i,j):return (i%nu)*nv+(j%nv)
    def ti(i,j):return i*(nv+1)+j
    faces=[];minimum_area=float("inf");minimum_uv=float("inf");minimum_orientation=float("inf")
    for i in range(nu):
        for j in range(nv):
            corners=[(vi(x,y),ti(x,y)) for x,y in ((i,j),(i+1,j),(i+1,j+1),(i,j+1))]
            for k in ((0,1,2),(0,2,3)):
                face=[corners[x] for x in k]
                pp=[positions[x] for x,_ in face];tt=[uvs[y] for _,y in face]
                g=cross(sub(pp[1],pp[0]),sub(pp[2],pp[0]))
                area=math.sqrt(dot(g,g))/2
                det=(tt[1][0]-tt[0][0])*(tt[2][1]-tt[0][1])-(tt[1][1]-tt[0][1])*(tt[2][0]-tt[0][0])
                orientation=min(dot(g,normals[x])/(2*area) for x,_ in face)
                require(area>1e-8 and det>1e-10 and orientation>0,"invalid source triangle")
                minimum_area=min(minimum_area,area);minimum_uv=min(minimum_uv,det);minimum_orientation=min(minimum_orientation,orientation)
                faces.append(face)
    with p.open("w") as f:
        f.write("o QualificationTorusUV\ns 1\n")
        for pos in positions:f.write("v %.10f %.10f %.10f\n"%pos)
        for uv in uvs:f.write("vt %.10f %.10f\n"%uv)
        for n in normals:f.write("vn %.10f %.10f %.10f\n"%n)
        for face in faces:f.write("f "+" ".join(f"{x+1}/{y+1}/{x+1}" for x,y in face)+"\n")
    mark("source_tangent_basis",{"positions":len(positions),"normals":len(normals),"uvs":len(uvs),"triangles":len(faces),"minimum_area_cm2":minimum_area,"minimum_uv_determinant":minimum_uv,"minimum_normal_orientation":minimum_orientation})
    return len(faces)
def prepare_fixture_material(mesh=None):
    # The OBJ importer creates this material in the isolated asset folder.
    # Persist the Nanite usage *before* registering the test component to
    # avoid the editor-only implicit flag and a different cooked shader map.
    path="/Game/NaniteGate/defaultMat.defaultMat"
    assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    if not assets.does_asset_exist(path):
        require(mesh is None,"missing imported fixture material")
        return
    mat=assets.load_asset(path)
    require(isinstance(mat,unreal.Material) and mat.get_path_name()==path,"unexpected fixture material")
    if mesh is not None:
        require(mesh.get_material(0)==mat,"fixture is bound to another material")
    usage=next((getattr(unreal.MaterialUsage,key) for key in ("MATUSAGE_NANITE","NANITE")
                if hasattr(unreal.MaterialUsage,key)),None)
    require(usage is not None,"Nanite material usage enum")
    lib=unreal.MaterialEditingLibrary
    if not lib.has_material_usage(mat,usage):
        lib.set_base_material_usage(mat,usage,True)
        require(lib.has_material_usage(mat,usage),"Nanite usage rejected")
        require(assets.save_loaded_asset(mat,False),"Nanite material save failed")
    if mesh is not None:
        mark("nanite_material_usage",dict(path=mat.get_path_name(),enabled=lib.has_material_usage(mat,usage)))
activity=None
def begin_activity():
    global activity
    expected=os.environ.get("UE_INTEL_GATE_ACTIVITY_SHA256")
    if not expected:return
    import hashlib
    sibling=project/"Content/Python/IntelQualificationActivity.py"
    require(sibling.resolve()==sibling and hashlib.sha256(sibling.read_bytes()).hexdigest()==expected,"activity helper mismatch")
    import IntelQualificationActivity as helper
    require(pathlib.Path(helper.__file__).resolve()==sibling,"unexpected activity helper")
    activity=helper.begin(project,unreal.SystemLibrary.get_command_line())
    mark("offscreen_activity",True)
def end_activity():
    if activity is not None:activity.close()
def tick(dt):
    if time.monotonic()<state["at"]:return
    try:
        if capture_pending():return
        ed=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        ac=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        require(ed and ac,"editor actor subsystems unavailable")
        if unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).is_in_play_in_editor():
            raise RuntimeError("PIE started outside the gate; abort without manipulating that world")
        world=ed.get_editor_world()
        phase=state["phase"]
        if phase=="setup":
            require(world,"isolated editor world unavailable")
            mark("runtime_capabilities",read_capabilities())
            require(all(results["runtime_capabilities"][k] for k in ("amd","nanite_platform","nanite_atomics","nanite_runtime","use_nanite","vsm_platform")),"real Nanite/VSM runtime prerequisites missing")
            # Start from a clean non-partitioned level instead of deleting actors.
            require(not unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages(),"refusing to replace unsaved map")
            world=unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
            require(world,"blank fixture creation")
            for c in ("r.ProfileGPU.ShowUI 0","r.ProfileGPU.ThresholdPercent 0","r.ProfileGPU.UnicodeOutput 0"):
                cmd(world,c)
            # Force an actual camera draw in offscreen mode. The LevelEditor
            # realtime API only removes a pre-existing override when True.
            unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
            prepare_fixture_material()
            mark("compute_raster",unreal.SystemLibrary.get_console_variable_int_value("r.Nanite.ComputeRasterization"))
            mark("aa_method",unreal.SystemLibrary.get_console_variable_int_value("r.AntiAliasingMethod"))
            if os.environ.get("UE_INTEL_GATE_GPU_DIAGNOSTIC")=="1":
                # Diagnostic only, uses the last generated qualification mesh.
                ss=unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
                mesh=unreal.load_asset("/Game/NaniteGate/QualificationTorusUV")
                require(mesh and ss.get_nanite_settings(mesh).get_editor_property("enabled"),"run the geometry fixture first")
                mark("partial_run","diagnostic GPU readback only")
            else:
                obj=OUT/"QualificationTorusUV.obj"
                mark("source_triangles",make_obj(obj))
                task=unreal.AssetImportTask()
                task.set_editor_property("filename",str(obj))
                task.set_editor_property("destination_path","/Game/NaniteGate")
                task.set_editor_property("automated",True)
                task.set_editor_property("save",True)
                task.set_editor_property("replace_existing",True)
                unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
                meshes=[x for x in task.get_objects() if isinstance(x,unreal.StaticMesh)]
                require(len(meshes)==1,"one imported mesh required")
                mesh=meshes[0]
                prepare_fixture_material(mesh)
                ss=unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
                s=ss.get_nanite_settings(mesh)
                s.set_editor_property("enabled",True)
                s.set_editor_property("fallback_target",unreal.NaniteFallbackTarget.PERCENT_TRIANGLES)
                s.set_editor_property("fallback_percent_triangles",1.0)
                s.set_editor_property("generate_fallback",unreal.NaniteGenerateFallback.ENABLED)
                ss.set_nanite_settings(mesh,s,True)
                require(ss.get_nanite_settings(mesh).get_editor_property("enabled"),"Nanite asset setting failed")
                require(unreal.get_editor_subsystem(unreal.EditorAssetSubsystem).save_loaded_asset(mesh,False),"mesh save")
            prepare_fixture_material(mesh)
            actor=ac.spawn_actor_from_class(unreal.StaticMeshActor,unreal.Vector(0,0,180))
            require(actor,"mesh actor")
            require(actor.static_mesh_component.set_static_mesh(mesh),"set test mesh")
            require(actor.static_mesh_component.static_mesh==mesh,"component readback")
            mark("mesh_bounds",str(actor.get_actor_bounds(False)))
            actor.set_actor_label("NaniteQualificationTorus")
            sun=ac.spawn_actor_from_class(unreal.DirectionalLight,unreal.Vector(0,0,500),unreal.Rotator(pitch=-40,yaw=-35,roll=0))
            sun.get_component_by_class(unreal.DirectionalLightComponent).set_intensity(0.5)
            fill=ac.spawn_actor_from_class(unreal.PointLight,unreal.Vector(0,-150,350))
            fill.get_component_by_class(unreal.PointLightComponent).set_intensity(20.0)
            p=unreal.Vector(330,-430,440);target=unreal.Vector(0,0,180)
            state["camera"]=(p,target)
            ed.set_level_viewport_camera_info(p,unreal.MathLibrary.find_look_at_rotation(p,target))
            mark("asset",mesh.get_path_name())
            mark("fallback_lod0_vertices",ss.get_number_verts(mesh,0))
            build=ss.get_lod_build_settings(mesh,0)
            props=dir(build)
            mikk=next((x for x in props if x.replace("_","").lower()=="usemikktspace"),None)
            require(mikk,"MikkTSpace property missing")
            mark("lod0_build",{"mikktspace":build.get_editor_property(mikk),"recompute_normals":build.get_editor_property("recompute_normals"),"recompute_tangents":build.get_editor_property("recompute_tangents")})
            require(results["lod0_build"]["mikktspace"],"MikkTSpace must remain enabled")
            state["actor"]=actor
            state["mesh"]=mesh
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_LIT)
            mark("cvars",{n:unreal.SystemLibrary.get_console_variable_int_value(n) for n in ("r.Nanite","r.Nanite.ProjectEnabled","r.Nanite.FastVisBufferClear","r.Nanite.AsyncRasterization")})
            require(results["cvars"]["r.Nanite"]==1 and results["cvars"]["r.Nanite.ProjectEnabled"]==1,"Nanite disabled")
            if os.environ.get("UE_INTEL_GATE_RECOMPILE_RASTER")=="1":
                # ShaderCompiler.cpp handles filename filters for globals, not
                # material maps. Nanite fixed raster uses MD_Surface's actual
                # engine default: rebuild that material as well, never "All".
                surface=unreal.load_asset("/Engine/EngineMaterials/WorldGridMaterial.WorldGridMaterial")
                require(surface and surface.get_name()=="WorldGridMaterial","default surface material not resident")
                cmd(world,"RecompileShaders /Engine/Private/Nanite/NaniteRasterizer.usf")
                cmd(world,"RecompileShaders Material "+surface.get_name())
                mark("fixed_raster_recompile_requested",surface.get_path_name())
            nxt("lit",15)
        elif phase=="lit":
            if os.environ.get("UE_INTEL_GATE_GPU_DIAGNOSTIC")=="1":
                nxt("dump_gpu",1)
                return
            # Use UE's real GPU profiler to distinguish executed RDG passes
            # from mere feature flags or visualizer availability.
            mark("profile_nanite_on_requested")
            unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
            cmd(world,"ProfileGPU")
            nxt("lit_capture",3)
        elif phase=="dump_gpu":
            # Use Epic's filtered GPU readback, not general editor captures.
            # Explicitly disallow uploads and directory popups for this run.
            mode=unreal.SystemLibrary.get_console_variable_int_value("r.Nanite.ComputeRasterization")
            targets=["*VisBuffer64*","*ShadingMask*","*RasterizeArgs*","*RasterizerArgs*","*VisibleClustersArgs*","*ClusterCount*","*SafeRaster*","*RasterBinMeta*","*RasterGroupMeta*","*RasterGroupIndirectArgs*","*RasterBinBuildArgs*","*ShadingBinMeta*","*ShadingBinData*","*ShadingBinScatterCounters*","*ShadingBinScatterRanges*","*ShadingDispatchArgs*","*ShadingBinAllocator*","*QueueState*","*NodeAndClusterCullArgs*","*MaterialDepth*"]
            request_readback(world,"GPU" if mode else "GPU_HW",targets)
            if mode:
                capture("nanite_lit")
                nxt("dump_unlit",8)
            else:
                capture("nanite_hw_lit")
                nxt("dump_restore",6)
        elif phase=="dump_restore":
            cmd(world,"r.Nanite.ComputeRasterization 1")
            require(unreal.SystemLibrary.get_console_variable_int_value("r.Nanite.ComputeRasterization")==1,"compute raster restore failed")
            mark("compute_raster_restored",1)
            nxt("dump_gpu",10)
        elif phase=="dump_unlit":
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_UNLIT)
            nxt("dump_unlit_capture",5)
        elif phase=="dump_unlit_capture":
            capture("nanite_unlit")
            nxt("close",3)
        elif phase=="lit_capture":
            capture("nanite_lit")
            nxt("fallback",6)
        elif phase=="triangles":
            require((OUT/"nanite_lit.png").is_file(),"lit screenshot")
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_VISUALIZE_NANITE)
            cmd(world,"r.Nanite.Visualize Triangles")
            nxt("triangles_capture",15)
        elif phase=="triangles_capture":
            capture("nanite_triangles")
            nxt("triangles_finish",6)
        elif phase=="triangles_finish":
            require((OUT/"nanite_triangles.png").is_file(),"triangle screenshot")
            cmd(world,"r.Nanite.Visualize off")
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_LIT)
            nxt("close",3)
        elif phase=="fallback":
            require((OUT/"nanite_lit.png").is_file(),"lit screenshot")
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_LIT)
            cmd(world,"r.Nanite 0")
            mark("runtime_nanite_off",read_capabilities())
            require(not results["runtime_nanite_off"]["use_nanite"],"Nanite off switch did not change runtime")
            nxt("fallback_capture",20)
        elif phase=="fallback_capture":
            mark("profile_nanite_off_requested")
            unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
            cmd(world,"ProfileGPU")
            nxt("fallback_image",3)
        elif phase=="fallback_image":
            capture("nanite_fallback")
            nxt("classic_unlit",6)
        elif phase=="classic_unlit":
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_UNLIT)
            nxt("classic_unlit_capture",5)
        elif phase=="classic_unlit_capture":
            capture("classic_full_unlit")
            nxt("reduce_fallback",5)
        elif phase=="reduce_fallback":
            ss=unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
            mesh=state["mesh"]
            s=ss.get_nanite_settings(mesh)
            s.set_editor_property("fallback_percent_triangles",0.02)
            ss.set_nanite_settings(mesh,s,True)
            require(ss.get_nanite_settings(mesh).get_editor_property("enabled"),"Nanite lost during fallback rebuild")
            state["actor"].static_mesh_component.set_static_mesh(mesh)
            reduced=ss.get_number_verts(mesh,0)
            mark("fallback_reduced_vertices",reduced)
            require(0 < reduced < results["fallback_lod0_vertices"]*0.25,"fallback not substantially reduced")
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_LIT)
            nxt("reduced_off",10)
        elif phase=="reduced_off":
            capture("nanite_reduced_fallback")
            nxt("reduced_on_prepare",8)
        elif phase=="reduced_on_prepare":
            cmd(world,"r.Nanite 1")
            require(read_capabilities()["use_nanite"],"Nanite failed to reactivate")
            nxt("reduced_on",15)
        elif phase=="reduced_on":
            capture("nanite_reduced_active")
            nxt("finish",5)
        elif phase=="finish":
            unreal.AutomationLibrary.set_editor_viewport_view_mode(unreal.ViewModeIndex.VMI_LIT)
            require((OUT/"nanite_fallback.png").is_file(),"fallback screenshot")
            cmd(world,"r.Nanite 1")
            mark("nanite_ab_captures_written")
            if os.environ.get("UE_INTEL_GATE_AB_ONLY")=="1":
                mark("partial_run","geometry controls only; no VSM or visualizer evidence")
                nxt("close",2)
                return
            # Exercise the actual VSM physical page pool, not just classic shadows.
            cube=unreal.load_asset("/Engine/BasicShapes/Cube.Cube")
            require(cube,"receiver mesh")
            floor=ac.spawn_actor_from_class(unreal.StaticMeshActor,unreal.Vector(0,0,-15))
            floor.static_mesh_component.set_static_mesh(cube)
            floor.set_actor_scale3d(unreal.Vector(10,10,.3))
            floor.set_actor_label("VSMReceiver")
            sun=next(a for a in ac.get_all_level_actors() if isinstance(a,unreal.DirectionalLight))
            sun.get_component_by_class(unreal.DirectionalLightComponent).set_mobility(unreal.ComponentMobility.MOVABLE)
            sun.set_actor_rotation(unreal.Rotator(pitch=-42,yaw=-30,roll=0),False)
            p=unreal.Vector(580,-730,620);target=unreal.Vector(0,0,100)
            state["camera"]=(p,target)
            ed.set_level_viewport_camera_info(p,unreal.MathLibrary.find_look_at_rotation(p,target))
            cmd(world,"r.Shadow.Virtual.MaxPhysicalPages 256")
            cmd(world,"r.Shadow.Virtual.Enable 1")
            require(unreal.SystemLibrary.get_console_variable_int_value("r.Shadow.Virtual.Enable")==1,"VSM switch rejected")
            mark("runtime_vsm",read_capabilities())
            require(results["runtime_vsm"]["use_vsm"],"VSM renderer did not activate")
            nxt("vsm_lit",30)
        elif phase=="vsm_lit":
            mark("profile_vsm_on_requested")
            unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
            cmd(world,"ProfileGPU")
            nxt("vsm_lit_image",3)
        elif phase=="vsm_lit_image":
            capture("vsm_lit")
            nxt("vsm_pages",8)
        elif phase=="vsm_pages":
            require((OUT/"vsm_lit.png").is_file(),"VSM lit capture")
            cmd(world,"r.Shadow.Virtual.Visualize vpage")
            nxt("vsm_page_capture",12)
        elif phase=="vsm_page_capture":
            capture("vsm_pages")
            nxt("vsm_off",8)
        elif phase=="vsm_off":
            require((OUT/"vsm_pages.png").is_file(),"VSM page capture")
            cmd(world,"r.Shadow.Virtual.Visualize off")
            cmd(world,"r.Shadow.Virtual.Enable 0")
            mark("runtime_vsm_off",read_capabilities())
            require(not results["runtime_vsm_off"]["use_vsm"],"VSM off switch did not change runtime")
            nxt("vsm_off_capture",20)
        elif phase=="vsm_off_capture":
            mark("profile_vsm_off_requested")
            unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_invalidate_viewports()
            cmd(world,"ProfileGPU")
            nxt("classic_shadow_image",3)
        elif phase=="classic_shadow_image":
            capture("classic_shadow")
            nxt("vsm_finish",8)
        elif phase=="vsm_finish":
            require((OUT/"classic_shadow.png").is_file(),"classic shadow capture")
            if os.environ.get("UE_INTEL_GATE_SHADOWS_ONLY")=="1":
                mark("partial_run","geometry and shadow controls; no triangle visualizer")
                nxt("close",3)
                return
            nxt("triangles",4)
        elif phase=="close":
            captures=sorted(p.name for p in OUT.glob("*.png"))
            mark("captures",captures)
            if not results.get("partial_run"):
                required={n+".png" for n in ("nanite_lit","nanite_fallback","classic_full_unlit","nanite_reduced_fallback","nanite_reduced_active","nanite_triangles","vsm_lit","vsm_pages","classic_shadow")}
                require(set(captures)==required,"incomplete capture set")
                # Captures alone do not establish renderer correctness.
                mark("capture_sequence_completed")
            # Close only this disposable qualification project using the
            # engine's official editor shutdown command, after saving evidence.
            require(unreal.EditorLoadingAndSavingUtils.save_map(world,"/Game/NaniteGate/GateCapture"+OUT.name.replace("-","")),"save qualification map")
            mark("close_requested")
            unreal.unregister_slate_post_tick_callback(handle);end_activity()
            cmd(world,"CLOSE_SLATE_MAINFRAME")
    except Exception:
        mark("failure",traceback.format_exc())
        unreal.unregister_slate_post_tick_callback(handle);end_activity()
begin_activity();mark("registered")
handle=unreal.register_slate_post_tick_callback(tick)
