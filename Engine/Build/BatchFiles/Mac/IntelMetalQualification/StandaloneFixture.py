"""Generate a deterministic cooked camera fixture, only in StandaloneV8Qualification."""
import unreal, pathlib, json
assert pathlib.Path(unreal.Paths.project_dir()).resolve().name=="StandaloneV8Qualification"
world=unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
assert world
ac=unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
assert ac
mesh=unreal.load_asset("/Engine/BasicShapes/Cube.Cube")
mat=unreal.load_asset("/Game/IntelQualification/SmokeMaterial")
assert mesh and mat
def box(name,loc,scale,material=None):
    a=ac.spawn_actor_from_class(unreal.StaticMeshActor,unreal.Vector(*loc))
    assert a
    a.set_actor_label(name)
    a.set_actor_scale3d(unreal.Vector(*scale))
    c=a.static_mesh_component
    c.set_static_mesh(mesh)
    if material:c.set_material(0,material)
    return a
box("RuntimeFloor",(0,0,-15),(14,14,.3))
box("RuntimeBlueCube",(0,0,100),(1,1,2),mat)
box("RuntimeLeftCube",(-230,40,50),(1,1,1))
box("RuntimeRightCube",(230,80,75),(1.2,1.2,1.5))
sun=ac.spawn_actor_from_class(unreal.DirectionalLight,unreal.Vector(0,0,450),unreal.Rotator(pitch=-40,yaw=-40,roll=0))
assert sun
light=sun.get_component_by_class(unreal.DirectionalLightComponent)
light.set_mobility(unreal.ComponentMobility.MOVABLE)
light.set_intensity(3.0)
camera_pos=unreal.Vector(650,-900,520)
rotation=unreal.MathLibrary.find_look_at_rotation(camera_pos,unreal.Vector(0,0,80))
camera=ac.spawn_actor_from_class(unreal.CameraActor,camera_pos,rotation)
assert camera
camera.set_actor_label("RuntimeViewCamera")
camera.set_editor_property("auto_activate_for_player",unreal.AutoReceiveInput.PLAYER0)
assert camera.get_editor_property("auto_activate_for_player")==unreal.AutoReceiveInput.PLAYER0
camera.camera_component.set_editor_property("field_of_view",65.)
player=ac.spawn_actor_from_class(unreal.PlayerStart,camera_pos,rotation)
assert player
assert unreal.EditorLoadingAndSavingUtils.save_map(world,"/Game/IntelQualification/RuntimeV8Map")
out=pathlib.Path(unreal.Paths.project_saved_dir())
out.mkdir(parents=True,exist_ok=True)
(out/"runtime-fixture.json").write_text(json.dumps({"camera":str(camera_pos),"rotation":str(rotation),"player_auto_activation":str(camera.get_editor_property("auto_activate_for_player")),"actors":[a.get_actor_label() for a in ac.get_all_level_actors()]},indent=2))
unreal.log("RUNTIME_V8_FIXTURE_SAVED")
