"""Install a matching Intel slice into the existing UE 5.9 engine, with rollback.
Run only with the editor, shader workers, and games closed.
The original ARM slice is retained; experimental features remain opt-in.
"""
from pathlib import Path
import argparse, datetime, hashlib, json, os, shutil, subprocess as sp, tempfile

def run(*a):
    return sp.check_output([str(x) for x in a],text=True).strip()

def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def copy(p,q):
    q.parent.mkdir(parents=True,exist_ok=True)
    sp.run(["/bin/cp","-c","-p",str(p),str(q)],check=True)

def symbols(p):
    return set(run("/usr/bin/nm","-arch","x86_64","-gjU",p).splitlines())

def merge_slice(original,candidate,out,temp):
    assert set(run("lipo","-archs",original).split())=={"x86_64","arm64"}
    assert run("lipo","-archs",candidate)=="x86_64"
    sp.run(["codesign","--verify","--strict",str(candidate)],check=True)
    if original.suffix==".dylib":
        assert symbols(original)==symbols(candidate),"export ABI mismatch: "+original.name
    arm=temp/("arm-"+original.name)
    sp.run(["lipo",str(original),"-thin","arm64","-output",str(arm)],check=True)
    # The candidate is already signed. Re-signing the merged file would also
    # rewrite the original architecture's signature, entitlements and CDHash.
    sp.run(["lipo",str(original),"-replace","x86_64",str(candidate),"-output",str(out)],check=True)
    check_arm=temp/("check-arm-"+original.name)
    sp.run(["lipo",str(out),"-thin","arm64","-output",str(check_arm)],check=True)
    check_intel=temp/("check-intel-"+original.name)
    sp.run(["lipo",str(out),"-thin","x86_64","-output",str(check_intel)],check=True)
    assert digest(arm)==digest(check_arm),"original ARM slice changed"
    assert digest(candidate)==digest(check_intel),"signed Intel slice changed"
    shutil.copymode(original,out)
    sp.run(["codesign","--verify","--all-architectures","--strict",str(out)],check=True)
    assert set(run("lipo","-archs",out).split())=={"x86_64","arm64"}

def require_idle():
    procs=run("ps","-axo","pid=,comm=").splitlines()
    active=[]
    service=Path.home()/"Library/Services/UnrealEditorServices.app/Contents/MacOS/UnrealEditorServices"
    for row in procs:
        pid,command=row.strip().split(maxsplit=1)
        exe=Path(command)
        if not exe.name.startswith(("UnrealEditor","ShaderCompileWorker","UnrealGame","StandaloneV8Qualification","UnrealBuildTool")):
            continue
        # The Finder service is not an editor and normally maps only its
        # own bundle. Confirm that from the OS instead of stopping it or
        # ignoring arbitrary processes that happen to have a similar name.
        if exe==service and exe.resolve()==exe:
            text=run("/usr/sbin/lsof","-nP","-a","-p",pid,"-d","txt","-Fn")
            mappings=[Path(x[1:]) for x in text.splitlines() if x.startswith("n")]
            if service in mappings and not any("Engine" in x.parts or x.name.startswith(("libUnrealEditor-","libShaderCompileWorker-","libUnrealGame-")) for x in mappings):
                continue
        active.append(row)
    if active:
        raise RuntimeError("Engine is in use: "+str(active))

def main():
    if not __debug__:
        raise RuntimeError("Do not disable installer checks with Python -O")
    p=argparse.ArgumentParser()
    p.add_argument("--engine",required=True,type=Path)
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--build-engine",required=True,type=Path)
    p.add_argument("--candidates",required=True,type=Path)
    p.add_argument("--backup",required=True,type=Path)
    p.add_argument("--phase",choices=["editor","runtime"],required=True)
    a=p.parse_args()
    e,w,b,t,backup=(x.resolve() for x in (a.engine,a.source,a.build_engine,a.candidates,a.backup))
    assert e.name=="Engine" and e.parent.name=="UE_5.9"
    for rel in ("Build/Build.version","Binaries/Mac/UnrealEditor.modules","Binaries/Mac/ShaderCompileWorker.modules"):
        assert json.loads((e/rel).read_text())==json.loads((b/rel).read_text()),rel
    assert json.loads((e/"Build/Build.version").read_text())["Changelist"]==61469031
    require_idle()
    specs=[]
    if a.phase=="editor":
        for name,folder in [("UnrealEditor-MetalRHI","v9-override"),("UnrealEditor-Core","core-override"),("UnrealEditor-Renderer","nanite-integration-override"),("UnrealEditor-RenderCore","nanite-integration-override"),("UnrealEditor-MetalShaderFormat","nanite-integration-override"),("ShaderCompileWorker-MetalShaderFormat","scw-override")]:
            f="lib"+name+".dylib"
            specs.append((Path("Binaries/Mac")/f,t/folder/f,True))
        changed=run("git","-C",w,"diff","--name-only","3eff67728","--","Engine/Source","Engine/Shaders").splitlines()
        for name in changed:
            rel=Path(name).relative_to("Engine")
            src=w/name
            assert src.is_file(),src
            if (b/rel).is_file() and "Tests" not in rel.parts:assert digest(src)==digest(b/rel),rel
            specs.append((rel,src,False))
    else:
        candidate=b/"Binaries/Mac/UnrealGame.intel-integrated"
        specs=[(Path("Binaries/Mac/UnrealGame"),candidate,True),(Path("Binaries/Mac/UnrealGame.app/Contents/MacOS/UnrealGame"),candidate,True)]
    assert specs
    epoch=backup/(datetime.datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+a.phase)
    epoch.mkdir(parents=True,exist_ok=False)
    staged=[]
    with tempfile.TemporaryDirectory(prefix="ue59-integrate-",dir=e.parent) as tmp:
        tmp=Path(tmp)
        for i,(rel,src,binary) in enumerate(specs):
            dst=e/rel
            assert dst.parent.resolve().is_relative_to(e) and not dst.is_symlink(),dst
            assert src.is_file()
            if dst.exists():
                assert dst.is_file() and dst.stat().st_uid==os.getuid(),dst
                copy(dst,epoch/"original"/rel)
                assert digest(dst)==digest(epoch/"original"/rel),dst
            stage=tmp/str(i)/dst.name
            stage.parent.mkdir()
            if binary:merge_slice(dst,src,stage,stage.parent)
            else:copy(src,stage)
            staged.append({"relative":str(rel),"original":digest(dst) if dst.exists() else None,"replacement":digest(stage),"stage":str(stage)})
            print("PREPARED",rel,flush=True)
        manifest=epoch/"manifest.json"
        def persist(status):
            manifest.write_text(json.dumps({"phase":a.phase,"engine":str(e),"state":status,"files":[{k:v for k,v in x.items() if k!="stage"} for x in staged]},indent=2))
        persist("prepared")
        done=[]
        try:
            for x in staged:
                require_idle()
                dst=e/x["relative"]
                assert not dst.is_symlink() and (digest(dst) if dst.exists() else None)==x["original"],dst
                assert digest(Path(x["stage"]))==x["replacement"]
                dst.parent.mkdir(parents=True,exist_ok=True)
                os.replace(x["stage"],dst)
                done.append(x)
                assert digest(dst)==x["replacement"]
                print("INSTALLED",x["relative"],flush=True)
            persist("installed")
        except BaseException:
            for x in reversed(done):
                dst=e/x["relative"]
                if x["original"] is None:dst.unlink()
                else:
                    rollback=tmp/("restore-"+str(len(done))+"-"+dst.name)
                    copy(epoch/"original"/x["relative"],rollback)
                    os.replace(rollback,dst)
                    assert digest(dst)==x["original"]
            persist("rolled_back")
            raise
    print("INTEGRATED_OFFICIAL_"+a.phase.upper()+"_PASS",epoch,flush=True)
if __name__=="__main__":main()
