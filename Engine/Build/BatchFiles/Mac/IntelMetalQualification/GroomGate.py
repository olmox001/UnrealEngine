"""Official MetaHuman wardrobe selection and card rendering, isolated test project."""
import unreal, pathlib, json, time, traceback, os
project=pathlib.Path(unreal.Paths.project_dir()).resolve()
if project.name!="MetaHumanGroomGate" or json.loads((project/"MetaHumanGroomGate.uproject").read_text()).get("Description")!="Independent visual gate for MetaHuman and software Lumen":
    raise RuntimeError("Only the disposable MetaHumanGroomGate fixture is allowed")
cards=os.environ.get("UE_INTEL_GATE_STRANDS")!="1"
out=pathlib.Path(unreal.Paths.project_saved_dir())/"GroomGate"/time.strftime("%Y%m%d-%H%M%S")
assembly="/Game/GroomAssembly/Run"+out.name.replace("-","")
out.mkdir(parents=True,exist_ok=True)
state={"phase":"init","at":time.monotonic()+15}
results={}
def mark(k,v=True):
    results[k]=v
    p=out/"results.tmp";p.write_text(json.dumps(results,indent=2,default=str));p.replace(out/"results.json")
    unreal.log("GROOM_GATE %s=%s"%(k,v))
def require(x,msg):
    if not x:raise RuntimeError(msg)
def nxt(p,t):state.update(phase=p,at=time.monotonic()+t)
def groom_inventory(actor):
    def prop(obj,*keys):
        last=None
        for key in keys:
            try:return obj.get_editor_property(key)
            except Exception as exc:last=exc
        raise last
    components=[]
    for c in actor.get_components_by_class(unreal.GroomComponent):
        a=prop(c,'groom_asset')
        b=prop(c,'binding_asset')
        item=dict(name=c.get_name(),asset=a.get_path_name() if a else None,binding=b.get_path_name() if b else None,
                  cards=bool(prop(c,'use_cards')),visible=bool(c.is_visible()))
        if a and a.get_name()=='Hair_S_Casual':
            item['overrides']=str(prop(c,'simulation_settings'))
            item['groups']=[]
            physics=prop(a,'hair_groups_physics','HairGroupsPhysics')
            lods=prop(a,'hair_groups_lod','HairGroupsLOD')
            assert len(physics)==len(lods) and len(lods)>0
            for i,group in enumerate(lods):
                solver=prop(physics[i],'solver_settings')
                result=dict(group=i,enabled=bool(prop(solver,'enable_simulation')),solver=str(prop(solver,'niagara_solver')),layers=[])
                for j,layer in enumerate(prop(group,'lo_ds','lods','LODs')):
                    result['layers'].append(dict(lod=j,geometry=str(prop(layer,'geometry_type')),binding=str(prop(layer,'binding_type')),
                                                   override=str(prop(layer,'simulation')),visible=bool(prop(layer,'visible','bVisible')),
                                                   screen=float(prop(layer,'screen_size'))))
                item['groups'].append(result)
        components.append(item)
    niagara=[]
    for n in actor.get_components_by_class(unreal.NiagaraComponent):
        ai=n.get_asset() if hasattr(n,"get_asset") else None
        niagara.append(dict(name=n.get_name(),system=ai.get_path_name() if ai else None,active=bool(n.is_active())))
    cv={n:unreal.SystemLibrary.get_console_variable_int_value(n) for n in ["r.HairStrands.Strands","r.HairStrands.Cards","r.HairStrands.MaxSimulatedLOD","r.HairStrands.Simulation"]}
    return dict(components=components,niagara=niagara,cvars=cv)

def check_rig_module():
    # Project plugin priority alone is not proof: dyld can resolve a transitive
    # @rpath dependency in Engine before the editor asks for the project plugin.
    target=project/"Plugins/RigVM/Binaries/Mac/libUnrealEditor-RigVMDeveloper.dylib"
    expected=os.environ.get("UE_INTEL_RIG_MODULE_SHA256")
    if not expected and not target.exists():
        return
    import hashlib,platform,subprocess
    require(platform.system()=="Darwin" and platform.machine()=="x86_64","Intel-only override")
    require(target.is_file() and target.resolve()==target and expected,"unexpected RigVM override")
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    require(digest==expected,"RigVM override hash")
    fields=subprocess.check_output(["/usr/sbin/lsof","-nP","-a","-p",str(os.getpid()),"-d","txt","-Fin"],text=True,timeout=12).splitlines()
    mappings=[]
    inode=None
    for line in fields:
        if line.startswith("f"):
            inode=None
        elif line.startswith("i"):
            inode=int(line[1:])
        elif line.startswith("n") and pathlib.Path(line[1:]).name==target.name:
            mappings.append(dict(path=line[1:],inode=inode))
    mark("rig_module",dict(pid=os.getpid(),actual=mappings,expected=digest))
    require(mappings==[dict(path=str(target),inode=target.stat().st_ino)],"unexpected loaded RigVMDeveloper")

def isolate_preview(world):
    # The subsystem can re-create its temporary actor during the build. Do not
    # assume its original Python wrapper still refers to the rendered actor.
    preview="/Script/MetaHumanDefaultEditorPipeline.MetaHumanDefaultEditorPipelineActor"
    isolated=[]
    for a in unreal.GameplayStatics.get_all_actors_of_class(world,unreal.Actor):
        if a.get_class().get_path_name()!=preview:continue
        a.set_is_temporarily_hidden_in_editor(True)
        a.set_actor_hidden_in_game(True)
        components=list(a.get_components_by_class(unreal.SkeletalMeshComponent))+list(a.get_components_by_class(unreal.GroomComponent))
        for c in components:c.set_visibility(False,True)
        require(a.is_temporarily_hidden_in_editor() and not any(c.is_visible() for c in components),"preview isolation")
        isolated.append(a.get_path_name())
    mark("isolated_preview",isolated)

def visible_actor(world,expected):
    # EditorActorSubsystem omits temporary MetaHuman preview actors. Their
    # geometry is still rendered. Query the actual world for the controls.
    models=[]
    for a in unreal.GameplayStatics.get_all_actors_of_class(world,unreal.Actor):
        if a.is_temporarily_hidden_in_editor():
            require(not any(c.is_visible() for c in list(a.get_components_by_class(unreal.SkeletalMeshComponent))+list(a.get_components_by_class(unreal.GroomComponent))),"unverified hidden renderable actor")
            continue
        if any(c.is_visible() for c in list(a.get_components_by_class(unreal.SkeletalMeshComponent))+list(a.get_components_by_class(unreal.GroomComponent))):
            models.append(a)
    require(len(models)==1 and models[0]==expected,"visible actor overlap: "+str([m.get_path_name() for m in models]))
    return models[0].get_path_name()

def check_assembly_rig(assets,bp):
    # Only import an explicitly staged copy of the qualification helper.
    import hashlib
    sibling=project/"Content/Python/RigVMFaceRegression.py"
    if not sibling.is_file():
        mark("rig_check_skipped","Missing RigVMFaceRegression.py; assembly remains unqualified")
        return
    require(sibling.resolve()==sibling and hashlib.sha256(sibling.read_bytes()).hexdigest()==os.environ.get("UE_INTEL_RIG_HELPER_SHA256"),"unverified rig test script")
    import RigVMFaceRegression as proof
    require(pathlib.Path(proof.__file__).resolve()==sibling,"unexpected rig test module")
    source=unreal.load_object(None,"/MetaHumanCharacter/Face/Face_ControlBoard_CtrlRig.Face_ControlBoard_CtrlRig")
    require(source,"source rig")
    _,links=proof.graph_links(source)
    require(sum(links.values())==1450,"unqualified rig source revision")
    rig=assets.load_asset(assembly+"/Common/Face/Face_ControlBoard_CtrlRig")
    require(rig and rig.get_path_name().startswith(assembly+"/Common/Face/"),"generated rig")
    data=proof.verify_recompile(rig,links)
    require(data["mouth"]["passed"],"mouth is not functional")
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    require(bp.generated_class() and "BS_UP_TO_DATE" in str(bp.status),"generated BP compile")
    data["after_blueprint"]=proof.require_topology(rig,links)
    data["after_blueprint_mouth"]=proof.mouth_proof(rig)
    require(data["after_blueprint_mouth"]["passed"],"mouth after Blueprint compile")
    (out/"rig-confirmation.json").write_text(json.dumps(data,indent=2,default=str))
    state["rig_check"]=(proof,rig,links)
    mark("rig_check_prepared",True)

def capture(n):
    w=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    mark("actor_"+n,visible_actor(w,state["actor"]))
    visible=state["hair"].is_visible()
    require(visible!=("without_front" in n),"invalid hair visibility control")
    mark("hair_enabled_"+n,visible)
    p=out/(n+".png")
    require(not p.exists(),"stale capture")
    # Lock framing to a head-height camera instead of the editor selection.
    # Camera jumps between frames made the old profile view unusable.
    side=n.endswith("_side")
    key="side_camera" if side else "front_camera"
    pos=unreal.Vector(72,20,174) if side else unreal.Vector(0,74,174)
    target=unreal.Vector(0,0,171)
    actor=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    if key not in state:
        camera=actor.spawn_actor_from_class(unreal.CameraActor,pos,unreal.MathLibrary.find_look_at_rotation(pos,target))
        require(camera,"camera fixture")
        camera.get_component_by_class(unreal.CameraComponent).set_field_of_view(62.)
        state[key]=camera
    mark("camera_"+n,str(state[key].get_actor_location()))
    task=unreal.AutomationLibrary.take_high_res_screenshot(1280,720,str(p),camera=state[key],force_game_view=True)
    require(task and task.is_valid_task(),"capture task")
    state["capture"]=(task,p,time.monotonic()+1200)
def capture_pending():
    c=state.get("capture")
    if not c:return False
    task,p,deadline=c
    if task.is_task_done() and p.is_file() and p.stat().st_size>=20:
        with p.open("rb") as f:
            f.seek(-12,2)
            if f.read()==bytes.fromhex("0000000049454e44ae426082"):
                mark("capture_"+p.stem,p.stat().st_size);state.pop("capture");return False
    require(time.monotonic()<deadline,"screenshot timeout")
    return True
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
        assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
        require(not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).is_in_play_in_editor(),"PIE project in use")
        w=ed.get_editor_world()
        p=state["phase"]
        if p=="init":
            require(w and ac and assets,"editor subsystems")
            require(not unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages(),"unsaved map")
            require(not unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages(),"unsaved content")
            check_rig_module()
            w=unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
            require(w,"blank map")
            config={k:unreal.SystemLibrary.get_console_variable_int_value("r.HairStrands."+k) for k in ("Cards","Strands")}
            mark("preview_policy",dict(cards=cards,config=config))
            require(config["Cards"]==1 and config["Strands"]==int(not cards),"unexpected hair profile")
            char=assets.load_asset("/Game/IntelQualification/IntelCharacter")
            require(char and char.get_editor_property("has_high_resolution_textures") and char.get_editor_property("has_face_dna_blendshapes"),"rig and texture source")
            mark("source_rig_and_highres",True)
            # The installed official test_set_character_grooms.py uses these same
            # internal collection methods for an authored MetaHuman character.
            item=unreal.load_asset("/MetaHumanCharacter/Optional/Grooms/Bindings/Hair/WI_Hair_S_Casual.WI_Hair_S_Casual")
            require(isinstance(item,unreal.MetaHumanWardrobeItem),"hair wardrobe asset")
            key=char.internal_collection.try_add_item_from_wardrobe_item(slot_name="Hair",wardrobe_item=item)
            require(key is not None,"add hair wardrobe item")
            char.internal_collection.default_instance.set_single_slot_selection(slot_name="Hair",item_key=key)
            selected=char.internal_collection.default_instance.get_slot_selections()
            require(any(str(s.slot_name)=="Hair" and s.selected_item.references_same_asset(key) for s in selected),"hair selection readback")
            v=char.viewport_settings
            v.always_use_hair_cards=cards
            char.viewport_settings=v
            char.set_editor_property("preview_material_type",unreal.MetaHumanCharacterSkinPreviewMaterial.EDITABLE)
            require(assets.save_loaded_asset(char,False),"save wardrobe source")
            sub=unreal.get_editor_subsystem(unreal.MetaHumanCharacterEditorSubsystem)
            require(sub.try_add_object_to_edit(char),"edit character")
            sub.assemble_for_preview(char)
            state.update(char=char,sub=sub)
            mark("wardrobe",item.get_path_name())
            mark("selected_slots",[str(s.slot_name) for s in selected])
            nxt("spawn",12)
        elif p=="spawn":
            actor=state["sub"].spawn_meta_human_actor(state["char"],True)
            require(actor,"preview actor")
            actor.set_actor_location(unreal.Vector(0,0,10),False,True)
            state["actor"]=actor
            sun=ac.spawn_actor_from_class(unreal.DirectionalLight,unreal.Vector(0,0,450),unreal.Rotator(pitch=-30,yaw=-100,roll=0))
            sun.get_component_by_class(unreal.DirectionalLightComponent).set_intensity(.5)
            light=ac.spawn_actor_from_class(unreal.PointLight,unreal.Vector(0,170,170))
            light.get_component_by_class(unreal.PointLightComponent).set_intensity(15.)
            for cmd in ("r.EyeAdaptationQuality 0","r.BloomQuality 0","r.MotionBlurQuality 0"):
                unreal.SystemLibrary.execute_console_command(w,cmd)
            pos=unreal.Vector(0,125,170)
            ed.set_level_viewport_camera_info(pos,unreal.MathLibrary.find_look_at_rotation(pos,unreal.Vector(0,0,165)))
            nxt("inspect",18)
        elif p=="inspect":
            g=state["actor"].get_components_by_class(unreal.GroomComponent)
            data=[]
            for c in g:
                asset=c.get_editor_property("groom_asset")
                binding=c.get_editor_property("binding_asset")
                data.append({"name":c.get_name(),"asset":asset.get_path_name() if asset else None,"binding":binding.get_path_name() if binding else None,"cards":c.get_editor_property("use_cards")})
            mark("groom_components",data)
            mark("preview_inventory",groom_inventory(state["actor"]))
            require(any(x["asset"] and "Hair_S_Casual" in x["asset"] and x["binding"] for x in data),"selected hair missing real binding")
            hair=next(c for c in g if c.get_editor_property("groom_asset") and "Hair_S_Casual" in c.get_editor_property("groom_asset").get_path_name())
            require(bool(hair.get_editor_property("use_cards"))==cards,"groom component path does not match profile")
            state["hair"]=hair
            mark("groom_bounds",str(unreal.SystemLibrary.get_component_bounds(hair)))
            mark("simulation_settings",str(hair.get_editor_property("simulation_settings")))
            capture("groom_front")
            nxt("side",5)
        elif p=="side":
            pos=unreal.Vector(115,40,170)
            ed.set_level_viewport_camera_info(pos,unreal.MathLibrary.find_look_at_rotation(pos,unreal.Vector(0,0,165)))
            nxt("side_capture",10)
        elif p=="side_capture":
            capture("groom_side");nxt("without_hair",5)
        elif p=="without_hair":
            state["hair"].set_visibility(False,True)
            require(not state["hair"].is_visible(),"groom visibility control")
            nxt("without_hair_capture",5)
        elif p=="without_hair_capture":
            capture("groom_without_front")
            nxt("restore_hair",4)
        elif p=="restore_hair":
            state["hair"].set_visibility(True,True)
            require(state["hair"].is_visible(),"restore groom")
            if os.environ.get("UE_INTEL_GATE_PREVIEW_ONLY")=="1":
                mark("partial_run","preview only; no assembly proof")
                nxt("finish",5)
            else:
                nxt("assembly",5)
        elif p=="assembly":
            char=state["char"];sub=state["sub"]
            ready=sub.can_build_meta_human(char,True)
            mark("buildable",ready)
            require(ready,"assembly prerequisites")
            params=unreal.MetaHumanCharacterEditorBuildParameters()
            params.pipeline_type=unreal.MetaHumanDefaultPipelineType.OPTIMIZED
            params.pipeline_quality=unreal.MetaHumanQualityLevel.MEDIUM
            params.absolute_build_path=assembly
            params.common_folder_path=assembly+"/Common"
            params.name_override="GroomCharacter"
            params.enable_wardrobe_item_validation=True
            mark("assembly_started",assembly)
            sub.build_meta_human(char,params)
            mark("assembly_requested")
            state["deadline"]=time.monotonic()+1200
            nxt("assembly_poll",15)
        elif p=="assembly_poll":
            paths=assets.list_assets(assembly,True,False)
            bps=[x for x in paths if x.split("/")[-1].startswith("BP_GroomCharacter")]
            if not bps:
                require(time.monotonic()<state["deadline"],"assembly timeout")
                nxt("assembly_poll",15);return
            bp=assets.load_asset(bps[0]);require(bp and bp.generated_class(),"groom blueprint")
            check_assembly_rig(assets,bp)
            # One official batch avoids one Slate/Metal progress window per package.
            require(paths and all(x.startswith(assembly+"/") for x in paths),"assembly scope")
            loaded=[assets.load_asset(x) for x in paths]
            require(all(loaded),"load assembled assets")
            require(assets.save_loaded_assets(loaded,False),"save assembled assets")
            for x in paths:
                package=project/"Content"/(x.removeprefix("/Game/").split(".")[0]+".uasset")
                require(package.is_file() and package.stat().st_size>0,"not saved: "+str(x))
            if "rig_check" in state:
                proof,rig,links=state["rig_check"]
                mark("rig_after_save",proof.require_topology(rig,links))
            mark("assembled_assets",len(paths))
            mark("assembled_blueprint",bp.get_path_name())
            isolate_preview(w)
            actor=ac.spawn_actor_from_class(bp.generated_class(),unreal.Vector(0,0,10))
            require(actor and actor.get_class()==bp.generated_class(),"assembled actor")
            mark("assembled_spawn_location",str(actor.get_actor_location()))
            state["actor"]=actor
            nxt("assembled_inspect",20)
        elif p=="assembled_inspect":
            g=state["actor"].get_components_by_class(unreal.GroomComponent)
            data=[]
            for c in g:
                asset=c.get_editor_property("groom_asset");binding=c.get_editor_property("binding_asset")
                data.append({"name":c.get_name(),"asset":str(asset),"binding":str(binding),"cards":c.get_editor_property("use_cards")})
            mark("assembled_grooms",data)
            require(any("Hair_S_Casual" in x["asset"] and "None" not in x["binding"] for x in data),"assembled hair binding")
            hair=next(c for c in g if c.get_editor_property("groom_asset") and c.get_editor_property("groom_asset").get_name()=="Hair_S_Casual")
            require(hair.is_visible() and hair.get_editor_property("binding_asset"),"assembled hair disabled")
            state["hair"]=hair
            mark("assembled_inventory",groom_inventory(state["actor"]))
            unreal.SystemLibrary.execute_console_command(w,"r.HairStrands.Dump.GroomComponent 1")
            capture("assembled_groom")
            nxt("assembled_side",5)
        elif p=="assembled_side":
            capture("assembled_groom_side")
            nxt("assembled_hide",5)
        elif p=="assembled_hide":
            state["hair"].set_visibility(False,True)
            require(not state["hair"].is_visible(),"assembled negative control")
            nxt("assembled_hidden",5)
        elif p=="assembled_hidden":
            capture("assembled_without_front")
            nxt("assembled_restore",5)
        elif p=="assembled_restore":
            state["hair"].set_visibility(True,True)
            require(state["hair"].is_visible(),"restore assembled groom")
            nxt("finish",5)
        elif p=="finish":
            mark("capture_sequence_completed")
            if not results.get("partial_run"):
                require(results.get("assembled_blueprint") and results.get("assembled_grooms"),"assembly not verified")
            mark("close_requested")
            unreal.unregister_slate_post_tick_callback(handle);end_activity()
            unreal.SystemLibrary.execute_console_command(w,"CLOSE_SLATE_MAINFRAME")
    except Exception:
        mark("failure",traceback.format_exc());unreal.unregister_slate_post_tick_callback(handle);end_activity()
        if state["phase"]=="init" and results.get("rig_module") and not results.get("preview_policy"):
            # This is our isolated preflight. There is no scene yet and no
            # generated change. Never close an editor with unsaved packages.
            if not (unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages() or unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages()):
                unreal.SystemLibrary.execute_console_command(w,"CLOSE_SLATE_MAINFRAME")
if "-run=" not in unreal.SystemLibrary.get_command_line().lower():
    begin_activity();mark("registered")
    handle=unreal.register_slate_post_tick_callback(tick)
