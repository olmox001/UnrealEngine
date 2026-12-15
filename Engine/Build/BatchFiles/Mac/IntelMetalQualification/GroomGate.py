"""Official MetaHuman wardrobe selection and card rendering, isolated test project."""
import unreal, pathlib, json, time, traceback
assert pathlib.Path(unreal.Paths.project_dir()).resolve().name=="MetaHumanGroomGate"
out=pathlib.Path(unreal.Paths.project_saved_dir())/"GroomGate"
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
def capture(n):
    p=out/(n+".png")
    require(not p.exists(),"stale capture")
    task=unreal.AutomationLibrary.take_high_res_screenshot(1280,720,str(p))
    require(task and task.is_valid_task(),"capture task")
    state["capture"]=(task,p,time.monotonic()+300)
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
def tick(dt):
    if time.monotonic()<state["at"]:return
    try:
        if capture_pending():return
        ed=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        ac=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
        w=ed.get_editor_world()
        p=state["phase"]
        if p=="init":
            require(w and ac and assets,"editor subsystems")
            for a in ac.get_all_level_actors():
                require(ac.destroy_actor(a),"remove template actor")
            char=assets.load_asset("/Game/IntelQualification/IntelCharacter")
            require(char and char.get_editor_property("has_high_resolution_textures") and char.get_editor_property("has_face_dna_blendshapes"),"rig and texture source")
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
            v.always_use_hair_cards=True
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
            require(any(x["asset"] and "Hair_S_Casual" in x["asset"] and x["binding"] for x in data),"selected hair missing real binding")
            capture("groom_cards_front")
            nxt("side",5)
        elif p=="side":
            pos=unreal.Vector(115,40,170)
            ed.set_level_viewport_camera_info(pos,unreal.MathLibrary.find_look_at_rotation(pos,unreal.Vector(0,0,165)))
            nxt("side_capture",10)
        elif p=="side_capture":
            capture("groom_cards_side");nxt("assembly",5)
        elif p=="assembly":
            char=state["char"];sub=state["sub"]
            ready=sub.can_build_meta_human(char,True)
            mark("buildable",ready)
            require(ready,"assembly prerequisites")
            params=unreal.MetaHumanCharacterEditorBuildParameters()
            params.pipeline_type=unreal.MetaHumanDefaultPipelineType.OPTIMIZED
            params.pipeline_quality=unreal.MetaHumanQualityLevel.MEDIUM
            params.absolute_build_path="/Game/GroomAssembly"
            params.common_folder_path="/Game/GroomAssembly/Common"
            params.name_override="GroomCharacter"
            params.enable_wardrobe_item_validation=True
            sub.build_meta_human(char,params)
            mark("assembly_requested")
            state["deadline"]=time.monotonic()+1200
            nxt("assembly_poll",15)
        elif p=="assembly_poll":
            paths=assets.list_assets("/Game/GroomAssembly",True,False)
            bps=[x for x in paths if x.split("/")[-1].startswith("BP_GroomCharacter")]
            if not bps:
                require(time.monotonic()<state["deadline"],"assembly timeout")
                nxt("assembly_poll",15);return
            bp=assets.load_asset(bps[0]);require(bp and bp.generated_class(),"groom blueprint")
            require(all(assets.save_loaded_asset(assets.load_asset(x),False) for x in paths),"save assembled assets")
            mark("assembled_assets",len(paths))
            mark("assembled_blueprint",bp.get_path_name())
            state["actor"].destroy_actor()
            actor=ac.spawn_actor_from_class(bp.generated_class(),unreal.Vector(0,0,10))
            require(actor,"assembled actor")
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
            capture("assembled_groom")
            nxt("finish",5)
        elif p=="finish":
            mark("capture_sequence_completed")
            unreal.unregister_slate_post_tick_callback(handle)
    except Exception:
        mark("failure",traceback.format_exc());unreal.unregister_slate_post_tick_callback(handle)
mark("registered")
handle=unreal.register_slate_post_tick_callback(tick)
