"""Functional installed-engine check of image decoding and MetaHuman wardrobe."""
import json, pathlib, struct, zlib, unreal
out=pathlib.Path(unreal.Paths.project_saved_dir())/"ImageWardrobeGate"
out.mkdir(parents=True,exist_ok=True)
results={}
def require(c,m):
    if not c:raise RuntimeError(m)
def mark(k,v):
    results[k]=v
    p=out/"results.tmp"
    p.write_text(json.dumps(results,indent=2))
    p.replace(out/"results.json")
    unreal.log("IMAGE_WARDROBE_GATE %s=%s"%(k,v))
def chunk(tag,data):
    return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)
try:
    # Non-square PNG, generated independently of Unreal and its image decoder.
    width,height=13,7
    pixels=b"".join(b"\0"+b"".join(bytes((x*17,y*31,231,255)) for x in range(width)) for y in range(height))
    png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(pixels))+chunk(b"IEND",b"")
    p=out/"probe.png";p.write_bytes(png)
    world=unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    for key,tex in (("png_file",unreal.RenderingLibrary.import_file_as_texture2d(world,str(p))),("png_buffer",unreal.RenderingLibrary.import_buffer_as_texture2d(world,list(png)))):
        require(tex,key+" decode failed")
        dims=[tex.blueprint_get_size_x(),tex.blueprint_get_size_y()] if hasattr(tex,"blueprint_get_size_x") else [tex.get_size_x(),tex.get_size_y()]
        require(dims==[width,height],key+" dimensions")
        mark(key,dims)
    # Check every registered wardrobe item loads as the correct type.
    reg=unreal.AssetRegistryHelpers.get_asset_registry()
    reg.search_all_assets(True)
    rows=reg.get_assets_by_path("/MetaHumanCharacter/Optional",recursive=True)
    items=[x for x in rows if str(x.asset_name).startswith("WI_")]
    require(len(items)>=96,"missing local wardrobe assets: "+str(len(items)))
    paths=[]
    for row in items:
        obj=row.get_asset()
        require(isinstance(obj,unreal.MetaHumanWardrobeItem),"invalid item "+str(row.asset_name))
        paths.append(obj.get_path_name())
    mark("wardrobe_items_loaded",len(paths))
    assets=unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    char=assets.load_asset("/Game/IntelQualification/IntelCharacter")
    require(char,"character fixture")
    selected={}
    for slot,folder in (("Hair","Hair"),("Eyebrows","Eyebrows"),("Beard","Beards"),("Mustache","Mustaches"),("Eyelashes","Eyelashes"),("Peachfuzz","Peachfuzz")):
        options=sorted(x for x in paths if "/Bindings/"+folder+"/" in x)
        require(options,"missing slot "+slot)
        item=unreal.load_asset(options[0])
        key=char.internal_collection.try_add_item_from_wardrobe_item(slot_name=slot,wardrobe_item=item)
        require(key is not None,"add "+slot)
        char.internal_collection.default_instance.set_single_slot_selection(slot_name=slot,item_key=key)
        selected[slot]=key
    outfit=unreal.load_asset("/MetaHumanCharacter/Optional/Clothing/WI_DefaultGarment.WI_DefaultGarment")
    require(isinstance(outfit,unreal.MetaHumanWardrobeItem),"default garment")
    key=char.internal_collection.try_add_item_from_wardrobe_item(slot_name="Outfits",wardrobe_item=outfit)
    require(key is not None,"add outfit")
    char.internal_collection.default_instance.set_single_slot_selection(slot_name="Outfits",item_key=key)
    selected["Outfits"]=key
    for selection in char.internal_collection.default_instance.get_slot_selections():
        name=str(selection.slot_name)
        if name in selected:
            require(selection.selected_item.references_same_asset(selected[name]),"wrong selection "+name)
            selected.pop(name)
    require(not selected,"missing selected slots "+str(list(selected)))
    mark("groom_slots_readback",6)
    mark("outfit_slot_readback",True)
    mark("pass",True)
except Exception as exc:
    mark("failure",str(exc))
    raise
