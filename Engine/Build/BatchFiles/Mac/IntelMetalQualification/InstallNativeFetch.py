"""Install the matching MSC vertex-fetch ABI in the existing UE 5.9 engine."""
from pathlib import Path
import argparse, datetime, json, os, shutil, tempfile, subprocess as sp
from InstallIntegratedBuild import digest, copy, merge_slice, run

def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--shader-format-only',action='store_true')
    group.add_argument('--residency-startup',action='store_true')
    group.add_argument('--runtime-variant',choices=('Shipping','DebugGame'))
    args=parser.parse_args()
    home=Path.home()
    t=home/"Library/Logs/UE59-Intel-Probe"
    w=home/"Progetti/UnrealEngine/Engine"
    b=home/"Progetti/UE59-ModuleBuild/Engine"
    e=Path("/Users/Shared/Epic Games/UE_5.9/Engine")
    d=t/("residency-startup-integrated" if args.residency_startup else "native-fetch-integrated")
    if args.runtime_variant:
        variant=args.runtime_variant
        d=t/(variant.lower()+"-integrated")
        if variant=="Shipping":
            assert "OFFICIAL_SHIPPING_CANDIDATE_PASS" in (t/"official-shipping-build.log").read_text()
        else:
            assert (d/"UnrealGame-Mac-DebugGame").is_file() and (t/"official-debuggame-link.log").is_file()
    elif args.residency_startup:
        assert "RESIDENCY_STARTUP_BUILD_PASS" in (t/"residency-startup-build.log").read_text()
    else:
        assert "NATIVE_FETCH_FINAL_BUILD_PASS" in (t/"native-fetch-fences-build.log").read_text()
    assert json.loads((e/"Build/Build.version").read_text())["Changelist"]==61469031
    for rel in ("Build/Build.version","Binaries/Mac/UnrealEditor.modules","Binaries/Mac/ShaderCompileWorker.modules"):
        assert json.loads((e/rel).read_text())==json.loads((b/rel).read_text()),rel
    active=[x for x in run("ps","-axo","pid=,comm=").splitlines()
            if Path(x.strip().split(maxsplit=1)[-1]).name in ("UnrealEditor","UnrealEditor-Cmd","ShaderCompileWorker","UnrealGame","StandaloneV8Qualification")]
    if args.runtime_variant:
        # Only the named game executable and its bundle are changed. A
        # qualification shader commandlet can continue without loading them.
        running=run("ps","-axo","command=").splitlines()
        target="UnrealGame-Mac-"+args.runtime_variant
        assert not any(target in x and not x.startswith(("python3 ","/usr/bin/python3 ")) for x in running if x.startswith(str(e/"Binaries/Mac"))),target
        # Identify actual UAT processes, not the shell containing this guard.
        for row in run("ps","-axo","pid=,comm=").splitlines():
            pid,comm=row.strip().split(maxsplit=1)
            if Path(comm).name in ("dotnet","AutomationTool","RunUAT"):
                command=run("ps","-p",pid,"-o","command=")
                assert "AutomationTool.dll" not in command and "BuildCookRun" not in command,("packaging active",pid)
        # A runtime variant is independent of the editor and other game
        # variants. Reject actual users of either target executable.
        targets=(e/"Binaries/Mac"/target,e/"Binaries/Mac"/(target+".app")/"Contents/MacOS"/target)
        for path in targets:
            probe=sp.run(["/usr/sbin/lsof","-t",str(path)],capture_output=True,text=True)
            assert probe.returncode in (0,1) and not probe.stdout.strip(),(path,probe.stdout,probe.stderr)
        assert not any(Path(x.strip().split(maxsplit=1)[-1]).name==target for x in run("ps","-axo","pid=,comm=").splitlines()),target
    else:
        assert not active,active
    specs=[]
    for n in ("libUnrealEditor-MetalRHI.dylib","libUnrealEditor-MetalShaderFormat.dylib","libShaderCompileWorker-MetalShaderFormat.dylib","UnrealGame"):
        specs.append((Path("Binaries/Mac")/n,d/n,True))
    app=e/"Binaries/Mac/UnrealGame.app"
    specs.append((app.relative_to(e)/"Contents/MacOS/UnrealGame",d/"UnrealGame",True))
    for group,names in [
      ("Source/Runtime/Apple/MetalRHI/Private",("MetalLegacyNativeFetch.h","MetalDynamicRHI.cpp","MetalVertexDeclaration.cpp","MetalHashedVertexDescriptor.cpp","MetalPipeline.cpp","MetalStateCache.cpp")),
      ("Source/Developer/Apple/MetalShaderFormat/Private",("MetalCompileShaderMSC.cpp","MetalShaderFormat.cpp"))]:
        for n in names:
            rel=Path(group)/n
            assert digest(w/rel)==digest(b/rel),rel
            specs.append((rel,w/rel,False))
    if args.shader_format_only:
        specs=[x for x in specs if x[0].name in ("libUnrealEditor-MetalShaderFormat.dylib","libShaderCompileWorker-MetalShaderFormat.dylib","MetalShaderFormat.cpp")]
        assert len(specs)==3
    if args.residency_startup:
        specs=[(Path("Binaries/Mac")/n,d/n,True) for n in ("libUnrealEditor-MetalRHI.dylib","libUnrealEditor-RenderCore.dylib","UnrealGame")]
        specs.append((app.relative_to(e)/"Contents/MacOS/UnrealGame",d/"UnrealGame",True))
        for rel in (Path("Source/Runtime/RenderCore/Private/RenderUtils.cpp"),*(Path("Source/Runtime/Apple/MetalRHI/Private")/n for n in ("MetalCommandBuffer.h","MetalCommandEncoder.cpp","MetalStateCache.cpp"))):
            assert digest(w/rel)==digest(b/rel),rel
            specs.append((rel,w/rel,False))
    suffix="-residency-startup" if args.residency_startup else "-format-version" if args.shader_format_only else "-native-fetch"
    if args.runtime_variant:
        name="UnrealGame-Mac-"+args.runtime_variant
        app=e/"Binaries/Mac"/(name+".app")
        candidate=d/name
        specs=[(Path("Binaries/Mac")/name,candidate,True),(app.relative_to(e)/"Contents/MacOS"/name,candidate,True)]
        suffix="-"+args.runtime_variant.lower()
    epoch=home/"Library/Application Support/UnrealIntel/5.9/official-backup"/(datetime.datetime.now().strftime("%Y%m%d-%H%M%S")+suffix)
    epoch.mkdir(parents=True,exist_ok=False)
    seal=app/"Contents/_CodeSignature/CodeResources"
    seal_rel=seal.relative_to(e)
    seal_hash=digest(seal) if seal.is_file() else None
    if seal_hash and not args.shader_format_only:copy(seal,epoch/"original"/seal_rel)
    staged=[]
    manifest=epoch/"manifest.json"
    def persist(status):
        manifest.write_text(json.dumps({"phase":suffix[1:],"engine":str(e),"state":status,
            "files":[{k:v for k,v in x.items() if k!="stage"} for x in staged]},indent=2))
    with tempfile.TemporaryDirectory(prefix="ue59-native-fetch-",dir=e.parent) as tmp:
        tmp=Path(tmp)
        for i,(rel,src,binary) in enumerate(specs):
            dst=e/rel
            assert dst.parent.resolve().is_relative_to(e) and not dst.is_symlink() and src.is_file(),dst
            original=digest(dst) if dst.is_file() else None
            if original:copy(dst,epoch/"original"/rel)
            stage=tmp/str(i)/dst.name;stage.parent.mkdir()
            if binary:merge_slice(dst,src,stage,stage.parent)
            else:copy(src,stage)
            staged.append({"relative":str(rel),"original":original,"replacement":digest(stage),"stage":str(stage)})
            print("PREPARED",rel,flush=True)
        persist("prepared")
        done=[]
        try:
            for x in staged:
                dst=e/x["relative"]
                os.replace(x["stage"],dst);done.append(x)
                assert digest(dst)==x["replacement"],dst
                print("INSTALLED",x["relative"],flush=True)
            if not args.shader_format_only:
                sp.run(["codesign","--force","--sign","-",str(app)],check=True)
                sp.run(["codesign","--verify","--strict",str(app)],check=True)
            for x in staged:
                dst=e/x["relative"]
                x["replacement"]=digest(dst)
                if dst.suffix==".dylib" or dst.name.startswith("UnrealGame"):
                    sp.run(["codesign","--verify","--strict",str(dst)],check=True)
            if not args.shader_format_only:
                staged.append({"relative":str(seal_rel),"original":seal_hash,"replacement":digest(seal)})
            persist("installed")
        except BaseException:
            for i,x in enumerate(reversed(done)):
                dst=e/x["relative"]
                if x["original"] is None:dst.unlink()
                else:
                    p=tmp/("restore-"+str(i))
                    copy(epoch/"original"/x["relative"],p);os.replace(p,dst)
                    assert digest(dst)==x["original"]
            if not args.shader_format_only:
                if seal_hash:
                    p=tmp/"restore-seal";copy(epoch/"original"/seal_rel,p);os.replace(p,seal)
                    assert digest(seal)==seal_hash
                elif seal.exists():seal.unlink()
            persist("rolled_back")
            raise
    if args.runtime_variant:
        print("OFFICIAL_"+args.runtime_variant.upper()+"_INSTALL_PASS",epoch,flush=True)
        return
    print("OFFICIAL_RESIDENCY_STARTUP_INSTALL_PASS" if args.residency_startup else "OFFICIAL_SHADER_FORMAT_VERSION_INSTALL_PASS" if args.shader_format_only else "OFFICIAL_NATIVE_FETCH_INSTALL_PASS",epoch,flush=True)
if __name__=="__main__":main()
