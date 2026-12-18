#!/usr/bin/env python3
"""Read-only source parity check for an installed UE 5.9 Intel/Metal build chain.

Compare selected Engine paths to an explicit commit and to the separate module
build and installed engine. Source parity is not binary or runtime validation.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys

DEFAULT_PATHS = [
    "Engine/Plugins/Runtime/RigVM/Source/RigVMDeveloper/Private/RigVMModel/RigVMController.cpp",
    "Engine/Shaders/Private/Nanite/NaniteShadeBinning.usf",
    "Engine/Shaders/Private/Nanite/NaniteWritePixel.ush",
    "Engine/Shaders/Private/TemporalSuperResolution/TSRDecimateHistory.usf",
    "Engine/Shaders/Public/Platform.ush",
    "Engine/Shaders/Public/Platform/Metal/MetalCommon.ush",
    "Engine/Source/Developer/Apple/MetalShaderFormat/Private/MetalCompileShaderMSC.cpp",
    "Engine/Source/Developer/Apple/MetalShaderFormat/Private/MetalShaderCompiler.cpp",
    "Engine/Source/Developer/Apple/MetalShaderFormat/Private/MetalShaderFormat.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalBindlessDescriptors.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalBuffer.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalCommandBuffer.h",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalCommandEncoder.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalCommandEncoder.h",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalDevice.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalDevice.h",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalDynamicRHI.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalHashedVertexDescriptor.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalLegacyNativeFetch.h",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalPipeline.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalRHI.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalRHIBuffer.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalRHIContext.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalRayTracing.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalStateCache.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalTexture.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalUAV.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/MetalVertexDeclaration.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Private/Shaders/Types/MetalComputeShader.cpp",
    "Engine/Source/Runtime/Apple/MetalRHI/Public/MetalRHIContext.h",
    "Engine/Source/Runtime/Apple/MetalRHI/Public/MetalResources.h",
    "Engine/Source/Runtime/Apple/MetalRHI/Public/MetalShaderResources.h",
    "Engine/Source/Runtime/Core/Private/Mac/MacPlatformMisc.cpp",
    "Engine/Source/Runtime/Core/Private/Misc/DataDrivenPlatformInfoRegistry.cpp",
    "Engine/Source/Runtime/Core/Tests/Experimental/UnifiedError/UnifiedErrorTests.cpp",
    "Engine/Source/Runtime/Core/Tests/Logging/StructuredLogFormatTest.cpp",
    "Engine/Source/Runtime/Engine/Private/ShaderCompiler/ShaderCompiler.cpp",
    "Engine/Source/Runtime/RHI/Public/MetalLegacyNanitePlatform.h",
    "Engine/Source/Runtime/RenderCore/Private/RenderUtils.cpp",
    "Engine/Source/Runtime/Renderer/Private/Nanite/NaniteCullRaster.cpp"
]
MAX_BYTES = 2 * 1024 * 1024
ALLOWED_PATH = re.compile(r"Engine/(?:[A-Za-z0-9_.+-]+/)*[A-Za-z0-9_.+-]+\Z")
COMMIT = re.compile(r"[a-fA-F0-9]{40}\Z")


def check(condition, why):
    if not condition:
        raise ValueError(why)


def relative(path):
    check(ALLOWED_PATH.fullmatch(path) and ".." not in PurePosixPath(path).parts
          and "." not in path.split("/"), f"Not a canonical Engine path: {path}")
    return path


def git_env():
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_")}
    return {**env, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}


def git(root, args, stdin=None):
    run = subprocess.run(
        ["git", "--no-pager", "--no-optional-locks", "-C", str(root), *args],
        input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=git_env(), timeout=45, check=False)
    check(run.returncode == 0, f"Read-only git failed: {args[0]} (exit {run.returncode})")
    return run.stdout


def bounded_path(root, path):
    pt = root / path
    check(pt.resolve() == pt, f"Symlink not permitted in comparison: {path}")
    return pt


def read(root, path):
    pt = bounded_path(root, path)
    try:
        fd = os.open(pt, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        first = os.fstat(stream.fileno())
        check(stat.S_ISREG(first.st_mode) and first.st_size <= MAX_BYTES,
              f"Expected a bounded regular source file: {path}")
        payload = stream.read(MAX_BYTES + 1)
        last = os.fstat(stream.fileno())
        check((first.st_ino, first.st_size, first.st_mtime_ns)
              == (last.st_ino, last.st_size, last.st_mtime_ns)
              and len(payload) == first.st_size, f"File changed during audit: {path}")
    return payload


def digest(obj):
    return hashlib.sha256(obj).hexdigest() if obj is not None else None


def read_blobs(root, oid, paths):
    # Bounded inputs for the real tool. Query batch-check before requesting bytes.
    request = "".join(f"{oid}:{p}\n" for p in paths).encode("ascii")
    meta = git(root, ["cat-file", "--batch-check"], request).decode("ascii").splitlines()
    check(len(meta) == len(paths), "Incomplete git object metadata")
    sizes = []
    for line in meta:
        fields = line.split()
        if fields[-1] == "missing":
            sizes.append(None)
        else:
            check(len(fields) == 3 and fields[1] == "blob", "Expected a git blob")
            size = int(fields[2])
            check(0 <= size <= MAX_BYTES, "Git blob exceeds source bound")
            sizes.append(size)
    check(sum(size or 0 for size in sizes) <= 20 * MAX_BYTES, "Git comparison exceeds total source bound")
    raw = git(root, ["cat-file", "--batch"], request)
    cursor = 0
    out = {}
    for path, size in zip(paths, sizes):
        nl = raw.find(b"\n", cursor)
        check(nl != -1, "Broken git batch header")
        header = raw[cursor:nl].decode("ascii").split()
        cursor = nl + 1
        if size is None:
            check(header[-1] == "missing", "Git object status changed")
            out[path] = None
        else:
            check(header[1:] == ["blob", str(size)] and raw[cursor + size:cursor + size + 1] == b"\n",
                  "Broken git blob framing")
            out[path] = digest(raw[cursor:cursor + size])
            cursor += size + 1
    check(cursor == len(raw), "Unconsumed git batch bytes")
    return out


def grade(ref, work, module, installed):
    if module is None or installed is None:
        return "SOURCE_NOT_PRESENT_IN_MODULE_OR_INSTALL"
    if module != installed:
        return "MODULE_INSTALL_SOURCE_MISMATCH"
    if work is None:
        return "WORKTREE_OMITS_PATH_MATCHES_REF" if ref == module else "WORKTREE_OMITS_PATH_MODULE_OUTSIDE_REF"
    if work != module:
        return "WORKTREE_DIFFERS_FROM_MODULE_AND_INSTALL"
    return "ALL_MATCH_REF" if ref == work else "ALL_MATCH_EACH_OTHER_NOT_REF"


def version(root):
    raw = read(root, "Engine/Build/Build.version")
    check(raw is not None, f"Missing UE Build.version: {root}")
    meta = json.loads(raw)
    check(meta.get("MajorVersion") == 5 and meta.get("MinorVersion") == 9,
          f"Expected UE 5.9: {root}")
    return {key: meta.get(key) for key in ("MajorVersion", "MinorVersion", "PatchVersion", "Changelist", "CompatibleChangelist")}


def audit(source, module, installed, revision, paths):
    check(len(set((source, module, installed))) == 3, "Use three distinct directories")
    check(git(source, ["rev-parse", "--show-toplevel"]).decode().strip() == str(source),
          "Source must be the actual Git worktree root")
    check(COMMIT.fullmatch(revision) is not None, "Supply the exact 40-character commit")
    head = git(source, ["rev-parse", "--verify", f"{revision}^{{commit}}"]).decode().strip()
    check(head == revision.lower(), "Resolved commit did not match input")
    revisions = {key: version(path) for key, path in
                 [("source", source), ("module_build", module), ("installation", installed)]}
    selected = [relative(p) for p in paths]
    check(0 < len(selected) <= 128 and len(set(selected)) == len(selected), "Use up to 128 distinct Engine paths")
    ref_hash = read_blobs(source, head, selected)
    rows = {}
    for name in selected:
        ref = ref_hash[name]
        work, build, release = [digest(read(root, name)) for root in (source, module, installed)]
        rows[name] = {"git_sha256": ref, "source_sha256": work, "module_sha256": build,
                      "installed_source_sha256": release, "status": grade(ref, work, build, release)}
    counts = {}
    for row in rows.values():
        status = row["status"]
        counts[status] = counts.get(status, 0) + 1
    return {
        "schema": "ue59-intel-metal-source-parity/1", "verified_git_base": head,
        "roots": {"source": str(source), "module_build": str(module), "installation": str(installed)},
        "version_labels": revisions, "source_path_counts": counts, "paths": rows,
        "scope": "Source bytes only. Do not infer loaded binaries, signed slices, rebuild or runtime from this audit.",
    }


def self_test():
    for bad in ("/Engine/Foo.cpp", "Engine/../Config/Foo.cpp", "Engine//Foo.cpp", "Engine/./Foo.cpp", "Config/Foo.cpp"):
        try:
            relative(bad)
        except ValueError:
            continue
        raise ValueError("Invalid path was accepted")
    for args, want in (
        (("a", "a", "a", "a"), "ALL_MATCH_REF"),
        (("a", "b", "b", "b"), "ALL_MATCH_EACH_OTHER_NOT_REF"),
        (("a", None, "a", "a"), "WORKTREE_OMITS_PATH_MATCHES_REF"),
        (("a", None, "b", "b"), "WORKTREE_OMITS_PATH_MODULE_OUTSIDE_REF"),
        (("a", "b", "b", "a"), "MODULE_INSTALL_SOURCE_MISMATCH"),
        (("a", "b", "a", "a"), "WORKTREE_DIFFERS_FROM_MODULE_AND_INSTALL"),
        ((None, "a", "a", None), "SOURCE_NOT_PRESENT_IN_MODULE_OR_INSTALL"),
    ):
        check(grade(*args) == want, "Invalid comparison status")
    return {"status": "PASS", "cases": 12}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "module-build", "installed"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--git-ref")
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        print(json.dumps(self_test(), sort_keys=True))
    else:
        check(all((args.source, args.module_build, args.installed, args.git_ref)),
              "Specify all three engines and --git-ref")
        paths = [p.resolve(strict=True) for p in (args.source, args.module_build, args.installed)]
        print(json.dumps(audit(*paths, args.git_ref, args.path or DEFAULT_PATHS), indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"Source parity audit: {exc}", file=sys.stderr)
        sys.exit(2)
