"""Independent offscreen reflection fixture. Run only inside LumenReflectionGate."""
import json, pathlib, time, traceback
import unreal
assert pathlib.Path(unreal.Paths.project_dir()).resolve().name=="LumenReflectionGate"
out=pathlib.Path(unreal.Paths.project_saved_dir())/"ReflectionGate"
out.mkdir(parents=True,exist_ok=True)
state={"phase":"setup","at":time.monotonic()+15}
results={}
def mark(k,v=True):
    results[k]=v
    p=out/"results.tmp"
    p.write_text(json.dumps(results,indent=2,default=str))
    p.replace(out/"results.json")
    unreal.log("REFLECTION_GATE %s=%s"%(k,v))
def require(x,msg):
    if not x:raise RuntimeError(msg)
def nxt(p,t):state.update(phase=p,at=time.monotonic()+t)
def cmd(w,c):unreal.SystemLibrary.execute_console_command(w,c)
def mat(name,color,rough,metal,emission=None):
    m=unreal.AssetToolsHelpers.get_asset_tools().create_asset(name,"/Game/ReflectionGate",unreal.Material,unreal.MaterialFactoryNew())
    require(m,name)
    lib=unreal.MaterialEditingLibrary
    def scalar(prop,value,y):
        c=lib.create_material_expression(m,unreal.MaterialExpressionConstant,-300,y)
        c.set_editor_property("r",value)
        require(lib.connect_material_property(c,"",prop),str(prop))
    def vector(prop,value,y):
        c=lib.create_material_expression(m,unreal.MaterialExpressionConstant3Vector,-300,y)
        c.set_editor_property("constant",unreal.LinearColor(*value,1))
        require(lib.connect_material_property(c,"",prop),str(prop))
    vector(unreal.MaterialProperty.MP_BASE_COLOR,color,0)
    scalar(unreal.MaterialProperty.MP_ROUGHNESS,rough,120)
    scalar(unreal.MaterialProperty.MP_METALLIC,metal,240)
    if emission:vector(unreal.MaterialProperty.MP_EMISSIVE_COLOR,emission,360)
    lib.recompile_material(m)
    require(unreal.get_editor_subsystem(unreal.EditorAssetSubsystem).save_loaded_asset(m,False),"save "+name)
    return m
def box(ac,cube,name,loc,scale,material,emitter=False):
    a=ac.spawn_actor_from_class(unreal.StaticMeshActor,unreal.Vector(*loc))
    require(a,name)
    a.set_actor_label(name);a.set_actor_scale3d(unreal.Vector(*scale))
    c=a.static_mesh_component;c.set_static_mesh(cube);c.set_material(0,material)
    if emitter:c.set_editor_property("emissive_light_source",True)
    return a
def capture(n):
    p=out/(n+".png")
    require(not p.exists(),"stale capture")
    task=unreal.AutomationLibrary.take_high_res_screenshot(1280,720,str(p))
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
def tick(dt):
    if time.monotonic()<state["at"]:return
    try:
        if capture_pending():return
        ed=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        ac=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        require(ed and ac,"editor actor subsystems unavailable")
        w=ed.get_editor_world()
        p=state["phase"]
        if p=="setup":
            require(w,"isolated editor world unavailable")
            # This project is disposable (see project-name assertion above).
            # Remove template lighting and geometry to isolate the test.
            for actor in ac.get_all_level_actors():
                require(ac.destroy_actor(actor),"remove template actor "+actor.get_name())
            cube=unreal.load_asset("/Engine/BasicShapes/Cube.Cube")
            require(cube,"engine mesh")
            mirror=mat("Mirror",(.8,.8,.8),.05,1)
            emitter=mat("RedEmitter",(.2,.01,.01),.8,0,(15,.02,.02))
            neutral=mat("Neutral",(.25,.25,.25),.9,0)
            # Camera looks toward +Y; the emitting panel is behind the camera.
            # Reflection rays from the mirror travel back to negative Y.
            box(ac,cube,"Mirror",(0,220,150),(5,.2,3),mirror)
            box(ac,cube,"OffscreenEmitter",(0,-650,150),(5,.2,3),emitter,True)
            box(ac,cube,"Floor",(0,-200,-15),(10,15,.3),neutral)
            pos=unreal.Vector(0,-400,150)
            ed.set_level_viewport_camera_info(pos,unreal.MathLibrary.find_look_at_rotation(pos,unreal.Vector(0,220,150)))
            for c in ("r.EyeAdaptationQuality 0","r.BloomQuality 0","r.MotionBlurQuality 0","r.Lumen.Reflections.ScreenTraces 0","r.Lumen.ScreenProbeGather.ScreenTraces 0","r.Lumen.HardwareRayTracing 0","r.Lumen.Reflections.Allow 1"):
                cmd(w,c)
            mark("cvars",{c:unreal.SystemLibrary.get_console_variable_int_value(c) for c in ("r.Lumen.Reflections.Allow","r.Lumen.Reflections.ScreenTraces","r.Lumen.HardwareRayTracing","r.ReflectionMethod","r.GenerateMeshDistanceFields")})
            require(results["cvars"]["r.Lumen.Reflections.ScreenTraces"]==0 and results["cvars"]["r.Lumen.HardwareRayTracing"]==0 and results["cvars"]["r.ReflectionMethod"]==1,"reflection isolation")
            nxt("on",40)
        elif p=="on":
            capture("reflection_on");nxt("disable",8)
        elif p=="disable":
            require((out/"reflection_on.png").is_file(),"on screenshot")
            cmd(w,"r.Lumen.Reflections.Allow 0");nxt("off",25)
        elif p=="off":
            capture("reflection_off");nxt("restore",8)
        elif p=="restore":
            require((out/"reflection_off.png").is_file(),"off screenshot")
            cmd(w,"r.Lumen.Reflections.Allow 1")
            mark("capture_sequence_completed")
            unreal.unregister_slate_post_tick_callback(handle)
    except Exception:
        mark("failure",traceback.format_exc());unreal.unregister_slate_post_tick_callback(handle)
mark("registered")
handle=unreal.register_slate_post_tick_callback(tick)
