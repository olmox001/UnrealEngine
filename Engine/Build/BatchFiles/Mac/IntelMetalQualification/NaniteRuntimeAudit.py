"""Read-only live RHI/RenderCore capability audit in the official Intel editor."""
import ctypes as C, json, pathlib, unreal
def read_capabilities():
    root=pathlib.Path(unreal.Paths.engine_dir()).resolve()
    assert root==pathlib.Path("/Users/Shared/Epic Games/UE_5.9/Engine")
    assert pathlib.Path(unreal.Paths.project_dir()).resolve().name=="NaniteGate"
    rhi=C.CDLL(str(root/"Binaries/Mac/libUnrealEditor-RHI.dylib"))
    render=C.CDLL(str(root/"Binaries/Mac/libUnrealEditor-RenderCore.dylib"))
    platform=C.c_uint16.in_dll(rhi,"GMaxRHIShaderPlatform").value
    assert platform==16,platform
    def get(lib,name,args=(),values=()):
        f=getattr(lib,name)
        f.argtypes=list(args)
        f.restype=C.c_bool
        return bool(f(*values))
    results={"shader_platform":platform,
        "amd":get(rhi,"_Z14IsRHIDeviceAMDv"),
        "nanite_platform":get(render,"_Z25DoesPlatformSupportNanite15EShaderPlatformb",(C.c_uint16,C.c_bool),(platform,True)),
        "nanite_atomics":get(render,"_Z22NaniteAtomicsSupportedv"),
        "nanite_runtime":get(render,"_Z24DoesRuntimeSupportNanite15EShaderPlatformbb",(C.c_uint16,C.c_bool,C.c_bool),(platform,True,True)),
        "nanite_quality":get(render,"_Z32DoesMaterialQualitySupportNanite15EShaderPlatformi",(C.c_uint16,C.c_int),(platform,unreal.SystemLibrary.get_console_variable_int_value("r.MaterialQualityLevel"))),
        "use_nanite":get(render,"_Z9UseNanite15EShaderPlatformbb",(C.c_uint16,C.c_bool,C.c_bool),(platform,True,True)),
        "vsm_platform":get(render,"_Z36DoesPlatformSupportVirtualShadowMaps15EShaderPlatform",(C.c_uint16,),(platform,)),
        "use_vsm":get(render,"_Z20UseVirtualShadowMaps15EShaderPlatform",(C.c_uint16,),(platform,))}
    return results
if __name__=="__main__":
    results=read_capabilities()
    out=pathlib.Path(unreal.Paths.project_saved_dir())/"NaniteGateUV"/"runtime-capabilities.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(results,indent=2))
    unreal.log("NANITE_RUNTIME_CAPABILITIES "+json.dumps(results))
