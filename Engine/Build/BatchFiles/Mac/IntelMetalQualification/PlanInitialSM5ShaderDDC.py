#!/usr/bin/env python3
"""Plan a stock UE 5.9 full DDC prebuild and a first-open Mac Intel SM5 A/B.

This tool is read-only: it emits argument arrays but never launches the editor,
writes to a project, changes platform defaults, or clears a cache.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import sys

GROOM_PROFILE = "Platforms/Mac/Config/DataDrivenPlatformInfo.IntelMac2Groom.ini"
GROOM_TEMPLATE = "Engine/Build/BatchFiles/Mac/IntelMetalQualification/Profiles/DataDrivenPlatformInfo.IntelMac2Groom.ini"
MAC_EXE = "Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
TRIAL = re.compile(r"[A-Za-z0-9_-]{1,24}\Z")
MAX_INPUT = 1024 * 1024


def require(ok, why):
    if not ok:
        raise ValueError(why)


def root(real):
    p = Path(real).expanduser().absolute()
    require(p.is_dir() and p.resolve(strict=True) == p, f"Use an existing physical root: {p}")
    return p


def safe(root_dir, p):
    require(p.is_absolute() and root_dir in p.parents and p.resolve() == p,
            f"Symlink or path outside the expected physical root: {p}")
    return p


def read_if_file(root_dir, p):
    p = safe(root_dir, p)
    if not p.exists():
        return None
    with p.open("rb") as f:
        a = os.fstat(f.fileno())
        require(stat.S_ISREG(a.st_mode) and a.st_size <= MAX_INPUT,
                f"Expected bounded configuration data: {p}")
        v = f.read(MAX_INPUT + 1)
        b = os.fstat(f.fileno())
        require(len(v) == a.st_size and (a.st_ino, a.st_size, a.st_mtime_ns)
                == (b.st_ino, b.st_size, b.st_mtime_ns), f"Input changed: {p}")
    return v


def sha(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def matching_version(install, build):
    observed = []
    for p in (install, build):
        b = read_if_file(p, p / "Engine/Build/Build.version")
        require(b is not None, f"Missing UE Build.version: {p}")
        m = json.loads(b)
        cut = tuple(m.get(k) for k in ("MajorVersion", "MinorVersion", "PatchVersion", "Changelist"))
        require(cut[:2] == (5, 9) and isinstance(cut[-1], int) and cut[-1] > 0,
                "Use the installed UE 5.9 cut and its corresponding module build")
        observed.append(cut)
    require(observed[0] == observed[1], "Installed and module-build changelists differ")
    return observed[0]


def check_profile(profile_name, actual, template, conflicting):
    if profile_name == "metal-sm5":
        return ["-metal", "-metalsm5"]
    require(profile_name == "intel-mac2-sm5-groom", "Unknown host profile")
    require(not conflicting and actual is not None and actual == template and template is not None,
            "Groom needs the exact per-project opt-in profile and no conflicting standard platform file")
    return ["-metal", "-metalsm5", "-IntelMac2Groom"]


def quoted(p):
    s = str(p)
    require(not re.search(r'[\x00-\x1f",()=]', s), "Unsupported character in DDC path")
    return '"' + s + '"'


def recipe(exe, descriptor, work, host_profile, version, pins):
    """Construct a single producer and two isolated GUI comparisons."""
    package = work / "Compressed.ddp"
    def local(k):
        # Do not derive from InstalledLocal: its environment, command-line and
        # Editor Preferences overrides are applied after Path and could redirect
        # a nominally cold run to the user's populated cache.
        return (f"IntelSM5Trial{k}=(Type=FileSystem,Path={quoted(work / k)},"
                "ReadOnly=false,DeleteUnused=false,Clean=false,Flush=false,PromptIfMissing=false)")
    producer = f'-DDC=(InstalledEnginePak,SeedWriter=(Type=WritePak,Filename={quoted(package)},Compressed=true),{local("P")})'
    first = f'-DDC=(InstalledEnginePak,{local("A")})'
    seeded = f'-DDC=(InstalledEnginePak,SeedReader=(Type=ReadPak,Filename={quoted(package)},Compressed=true),{local("B")})'
    def env(k):
        return [f"-UserDir={work / (k + 'User')}", f"-ShaderWorkingDir={work / (k + 'Shaders')}",
                f"-ABSLOG={work / (k + '.log')}",
                "-LogCmds=LogShaders Log,LogMaterial Verbose,LogShaderCompilers Display,LogDerivedDataCache Display"]
    base = [str(exe), str(descriptor)]
    return {
        "status": "PLANNED_ONLY", "schema": "ue59-intel-metal-cold-ddc/1", "engine_version": version,
        "profile_pins_sha256": pins, "stage_pak": str(package),
        "expected_local_stores": {f"IntelSM5Trial{k}": str(work / k) for k in "PAB"},
        "producer": base + host_profile + ["-Run=DerivedDataCache", "-fill", "-Dev", "-AllowCommandletRendering",
                                           "-TargetPlatform=All", "-Unattended", producer] + env("P"),
        "control_first_open": base + host_profile + [first] + env("A"),
        "seeded_first_open": base + host_profile + [seeded] + env("B"),
        "required_empty_stage_dirs": [str(work / name) for k in "PAB"
                                      for name in (k, k+"User", k+"Shaders")],
        "limits": [
            "The host SM5 flags affect the Intel Radeon path only; the DDC commandlet requests all installed targets and their configured shader formats.",
            "The project is input. This planner starts nothing. Before execution an owner must authorize that real project and confirm paths, including native Unreal launch side effects, stay within its approved workspace.",
            "Do not run alongside another editor or remove existing cache data. Native exclusion policy and missing SDKs remain visible as unverified coverage; do not silently narrow the manifest.",
            "Keep startup asset and plugin settings identical. Measure map/viewport readiness and tools/MCP readiness if enabled, global/material shader jobs and cache hit evidence. Separate driver PSO creation and gameplay timing from CPU shader compilation.",
            "Use the named dedicated FileSystem stores. Verify the exact writable path and expected pak(s) in each native log; reject graph fallback or an unexpected cache store.",
            "Use two distinct empty writable caches. Carry the pak only after closed native output, complete asset/format coverage and a measured comparison with no feature regressions.",
        ],
    }


def make_plan(engine, module_build, project, trial, profile_name):
    require(platform.system() == "Darwin" and platform.machine() == "x86_64",
            "This first-open plan is for native macOS on Intel")
    require(TRIAL.fullmatch(trial), "Use a new short ASCII trial ID")
    install, build = root(engine), root(module_build)
    require(install != build, "Use the distinct module build to contain scratch")
    ver = matching_version(install, build)
    exe = safe(install, install / MAC_EXE)
    require(exe.is_file(), "Missing installed Mac UnrealEditor")
    project = Path(project).expanduser().absolute()
    require(project.suffix == ".uproject" and project.resolve(strict=True) == project and project.is_file(),
            "Supply a physical Unreal project descriptor")
    proj = project.parent
    work = safe(build, build / "Saved/IntelMetalColdDDC" / trial)
    require(not work.exists() or (work.is_dir() and not any(work.iterdir())), "Use a fresh, empty trial location")
    # The FileSystem DDC has a conservative absolute path limit on Mac. The
    # project path is not used for any of the three writable cache stores.
    require(max(len(str(work / k)) for k in "PAB") < 100, "Choose a shorter physical module-build path")
    cfg_paths = [project.name, "Config/DefaultEngine.ini", "Config/DefaultGame.ini",
                 "Config/DefaultDeviceProfiles.ini", "Config/Mac/MacEngine.ini",
                 "Platforms/Mac/Config/DataDrivenPlatformInfo.ini", GROOM_PROFILE]
    observed = {p: read_if_file(proj, proj / p) for p in cfg_paths}
    manifest = json.loads(observed[project.name])
    require(isinstance(manifest, dict) and manifest.get("FileVersion"), "Invalid .uproject metadata")
    groom_example = read_if_file(install, install / GROOM_TEMPLATE) if profile_name != "metal-sm5" else None
    used = check_profile(profile_name, observed[GROOM_PROFILE], groom_example,
                         observed["Platforms/Mac/Config/DataDrivenPlatformInfo.ini"] is not None)
    pins = {"Project/" + p: sha(v) for p, v in observed.items()}
    files = ["Engine/Build/Build.version", "Engine/Config/BaseEngine.ini",
             "Engine/Config/Mac/MacEngine.ini", "Engine/Config/Mac/DataDrivenPlatformInfo.ini",
             "Engine/Binaries/Mac/UnrealEditor.modules", "Engine/Binaries/Mac/ShaderCompileWorker.modules",
             "Engine/Source/Developer/Apple/MetalShaderFormat/Private/MetalShaderFormat.cpp",
             "Engine/Source/Runtime/Renderer/Private/Nanite/NaniteCullRaster.cpp"]
    pins.update({"Engine/" + path.removeprefix("Engine/"): sha(read_if_file(install, install/path)) for path in files})
    return recipe(exe, project, work, used, ver, pins)


def self_test():
    def check(x):
        require(x, "Plan self-test failed")
    p = recipe(Path("/Engine/Editor"), Path("/UnrealAssetFixture/Example.uproject"),
               Path("/UE59Module/Saved/IntelMetalColdDDC/Example"), ["-metal", "-metalsm5"], (5, 9, 0, 1), {})
    raw = p["producer"]
    check(all(f in raw for f in ("-TargetPlatform=All", "-fill", "-Dev", "-AllowCommandletRendering")))
    check(not set(raw) & {"-StartupOnly", "-ProjectOnly", "-NullRHI", "-metalsm6", "-DryRun"})
    check("-IntelMac2Groom" in check_profile("intel-mac2-sm5-groom", b"config", b"config", False))
    check("-IntelMac2Groom" not in check_profile("metal-sm5", b"config", b"config", True))
    for actual, ref, conflict in ((None, b"valid", False), (b"changed", b"valid", False), (b"valid", b"valid", True)):
        try:
            check_profile("intel-mac2-sm5-groom", actual, ref, conflict)
        except ValueError:
            continue
        raise ValueError("Invalid Groom opt-in was accepted")
    check(p["control_first_open"] != p["seeded_first_open"] and set(p["required_empty_stage_dirs"]).isdisjoint({"/UnrealAssetFixture"}))
    check(any("WritePak" in s and "InstalledEnginePak" in s for s in raw))
    check(any("SeedReader" in s and "Compressed.ddp" in s for s in p["seeded_first_open"]))
    graphs = tuple(next(arg for arg in p[name] if arg.startswith("-DDC="))
                   for name in ("producer", "control_first_open", "seeded_first_open"))
    for k, graph in zip("PAB", graphs):
        check(f'IntelSM5Trial{k}=(Type=FileSystem,Path="{p["expected_local_stores"][f"IntelSM5Trial{k}"]}",'
              "ReadOnly=false,DeleteUnused=false,Clean=false,Flush=false" in graph)
        check(not any(token in graph for token in ("InstalledLocal", "EnvPathOverride", "EditorOverrideSetting",
                                                   "CommandLineOverride", "ZenLocal", "Cloud", "Base=")))
    check(len(set(p["expected_local_stores"].values())) == 3)
    check("SeedWriter" not in graphs[1] and "SeedReader" not in graphs[1]
          and "SeedWriter" not in graphs[2] and "SeedReader" not in graphs[0])
    return {"status": "PASS", "checks": 18, "scope": "argv, backend-isolation and profile rules only; no UE invocation"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", type=Path)
    p.add_argument("--module-build", type=Path)
    p.add_argument("--project", type=Path)
    p.add_argument("--trial")
    p.add_argument("--profile", choices=("metal-sm5", "intel-mac2-sm5-groom"), default="metal-sm5")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        out = self_test()
    else:
        require(all((a.engine, a.module_build, a.project, a.trial)), "Specify all input roots and a trial ID")
        out = make_plan(a.engine, a.module_build, a.project, a.trial, a.profile)
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as e:
        print(f"Cannot plan an Intel SM5 DDC build: {e}", file=sys.stderr)
        sys.exit(2)
