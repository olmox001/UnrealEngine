import unreal, pathlib, json, time, traceback
OUT=pathlib.Path(unreal.Paths.project_saved_dir())/"VisualGate"
OUT.mkdir(parents=True,exist_ok=True)
r={}; state={"phase":"setup","at":time.monotonic()+12}
def mark(k,v=True):
    r[k]=v
    tmp=OUT/"results.tmp"
    tmp.write_text(json.dumps(r,indent=2,default=str))
    tmp.replace(OUT/"results.json")
    unreal.log("VISUAL_GATE %s=%s"%(k,v))
def require(x,msg):
    if not x: raise RuntimeError(msg)
def nxt(phase,delay):
    state.update(phase=phase,at=time.monotonic()+delay)
def command(world,cmd):unreal.SystemLibrary.execute_console_command(world,cmd)
def capture(name):
    p=OUT/(name+".png")
    require(not p.exists(),"stale screenshot "+name)
    unreal.AutomationLibrary.take_high_res_screenshot(1280,720,str(p))
def camera(ed,loc,target):
    p=unreal.Vector(*loc);t=unreal.Vector(*target)
    ed.set_level_viewport_camera_info(p,unreal.MathLibrary.find_look_at_rotation(p,t))
def material(name,color,emission=None):
    p="/Game/IntelQualification/"+name
    m=unreal.EditorAssetLibrary.load_asset(p)
    if not m:
        m=unreal.AssetToolsHelpers.get_asset_tools().create_asset(name,"/Game/IntelQualification",unreal.Material,unreal.MaterialFactoryNew())
    require(m,"material "+name)
    lib=unreal.MaterialEditingLibrary
    lib.delete_all_material_expressions(m)
    c=lib.create_material_expression(m,unreal.MaterialExpressionConstant3Vector,-300,0)
    c.set_editor_property("constant",unreal.LinearColor(*color,1))
    require(lib.connect_material_property(c,"",unreal.MaterialProperty.MP_BASE_COLOR),"base color link")
    rough=lib.create_material_expression(m,unreal.MaterialExpressionConstant,-300,150)
    rough.set_editor_property("r",.85)
    require(lib.connect_material_property(rough,"",unreal.MaterialProperty.MP_ROUGHNESS),"roughness link")
    if emission:
        c=lib.create_material_expression(m,unreal.MaterialExpressionConstant3Vector,-300,300)
        c.set_editor_property("constant",unreal.LinearColor(*emission,1))
        require(lib.connect_material_property(c,"",unreal.MaterialProperty.MP_EMISSIVE_COLOR),"emissive link")
    lib.recompile_material(m)
    require(unreal.EditorAssetLibrary.save_loaded_asset(m,False),"save material")
    return m
def box(ac,cube,name,loc,scale,mat,emissive=False):
    a=ac.spawn_actor_from_class(unreal.StaticMeshActor,unreal.Vector(*loc))
    require(a,name)
    a.set_actor_label(name);a.set_actor_scale3d(unreal.Vector(*scale))
    c=a.static_mesh_component;c.set_static_mesh(cube);c.set_material(0,mat)
    if emissive:c.set_editor_property("emissive_light_source",True)
    return a
def tick(dt):
    if time.monotonic()<state["at"]:return
    try:
        ed=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        ac=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        lv=unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
        world=ed.get_editor_world()
        p=state["phase"]
        if p=="setup":
            require(lv.load_level("/Game/IntelQualification/SmokeMap"),"fixture map")
            world=ed.get_editor_world()
            for a in ac.get_all_level_actors():
                if a.get_actor_label() in ("TestCube","TestCube2","SceneCapture2D","SceneCapture2D2","PlayerStart"):
                    require(ac.destroy_actor(a),"remove fixture "+a.get_actor_label())
                elif a.get_actor_label() in ("Fill","Rim"):
                    for c in a.get_components_by_class(unreal.LightComponent):c.set_intensity(300.0)
                elif isinstance(a,unreal.DirectionalLight):
                    a.get_component_by_class(unreal.DirectionalLightComponent).set_intensity(2.5)
            for cmd in ("r.EyeAdaptationQuality 0","r.BloomQuality 0","r.MotionBlurQuality 0","r.Lumen.ScreenProbeGather.ScreenTraces 0","r.Lumen.Reflections.ScreenTraces 0"):
                command(world,cmd)
            char=assets.load_asset("/Game/IntelQualification/IntelCharacter")
            require(char,"MetaHuman source asset")
            sub=unreal.get_editor_subsystem(unreal.MetaHumanCharacterEditorSubsystem)
            char.set_editor_property("preview_material_type",unreal.MetaHumanCharacterSkinPreviewMaterial.EDITABLE)
            require(sub.try_add_object_to_edit(char),"MetaHuman initialization")
            sub.assemble_for_preview(char)
            state.update(char=char,sub=sub)
            mark("resources",{"preview":str(char.get_editor_property("preview_material_type")),"body_textures":len(char.get_editor_property("body_textures")),"face_textures":len(char.get_editor_property("synthesized_face_textures")),"highres":char.get_editor_property("has_high_resolution_textures"),"face_blendshapes":char.get_editor_property("has_face_dna_blendshapes"),"buildable":sub.can_build_meta_human(char,True)})
            nxt("spawn",8)
        elif p=="spawn":
            actor=state["sub"].spawn_meta_human_actor(state["char"],True)
            require(actor,"MetaHuman actor")
            actor.set_actor_location(unreal.Vector(0,0,2),False,True)
            meshes=actor.get_components_by_class(unreal.SkeletalMeshComponent)
            require(len(meshes)==2,"expected body and face")
            mark("meshes",{m.get_name():{"asset":str(m.get_editor_property("skeletal_mesh_asset")),"materials":[str(m.get_material(i)) for i in range(m.get_num_materials())]} for m in meshes})
            state["actor"]=actor
            camera(ed,(0,270,90),(0,0,90))
            nxt("front",12)
        elif p=="front":
            capture("mh_front")
            nxt("face",6)
        elif p=="face":
            require((OUT/"mh_front.png").is_file(),"front screenshot missing")
            camera(ed,(0,115,157),(0,0,153))
            nxt("face_capture",5)
        elif p=="face_capture":
            capture("mh_face")
            nxt("lumen_setup",6)
        elif p=="lumen_setup":
            require((OUT/"mh_face.png").is_file(),"face screenshot missing")
            state["actor"].destroy_actor()
            state["sub"].remove_object_to_edit(state["char"])
            for a in ac.get_all_level_actors():
                if a.get_actor_label() in ("Floor","Fill","Rim","DirectionalLight","SkyLight"):
                    require(ac.destroy_actor(a),"remove fixture actor")
            cube=unreal.load_asset("/Engine/BasicShapes/Cube.Cube")
            require(cube,"engine cube")
            white=material("GateNeutral",(.32,.32,.32))
            red=material("GateEmitter",(.2,.015,.015),(12.,.08,.04))
            box(ac,cube,"ReceiverFloor",(0,0,-15),(8,8,.3),white)
            box(ac,cube,"ReceiverWall",(0,300,150),(8,.25,3),white)
            box(ac,cube,"ReceiverSide",(350,0,150),(.25,6,3),white)
            box(ac,cube,"Emitter",(0,120,125),(2,.15,2.4),red,True)
            box(ac,cube,"Occluder",(-125,0,65),(.3,1.4,1.3),white)
            camera(ed,(-550,-440,230),(0,100,90))
            mark("lumen_cvars",{c:unreal.SystemLibrary.get_console_variable_int_value(c) for c in ("r.Lumen.Supported","r.DynamicGlobalIlluminationMethod","r.ReflectionMethod","r.Lumen.HardwareRayTracing","r.GenerateMeshDistanceFields","r.Lumen.ScreenProbeGather.ScreenTraces","r.Lumen.Reflections.ScreenTraces")})
            require(r["lumen_cvars"]["r.Lumen.ScreenProbeGather.ScreenTraces"]==0 and r["lumen_cvars"]["r.Lumen.HardwareRayTracing"]==0,"software isolation")
            nxt("lumen_on",35)
        elif p=="lumen_on":
            command(world,"r.ProfileGPU.ThresholdPercent 0")
            command(world,"r.ProfileGPU.TableFormatting 0")
            command(world,"ProfileGPU")
            capture("lumen_on")
            nxt("lumen_disable",8)
        elif p=="lumen_disable":
            require((OUT/"lumen_on.png").is_file(),"lumen screenshot missing")
            command(world,"r.Lumen.DiffuseIndirect.Allow 0")
            command(world,"r.Lumen.Reflections.Allow 0")
            nxt("lumen_off",25)
        elif p=="lumen_off":
            capture("lumen_off")
            nxt("finish",8)
        elif p=="finish":
            require((OUT/"lumen_off.png").is_file(),"lumen off screenshot missing")
            command(world,"r.Lumen.DiffuseIndirect.Allow 1")
            command(world,"r.Lumen.Reflections.Allow 1")
            mark("captures",[p.name for p in OUT.glob("*.png")])
            mark("capture_sequence_completed")
            unreal.unregister_slate_post_tick_callback(handle)
    except Exception:
        mark("failure",traceback.format_exc());unreal.unregister_slate_post_tick_callback(handle)
mark("registered")
handle=unreal.register_slate_post_tick_callback(tick)
