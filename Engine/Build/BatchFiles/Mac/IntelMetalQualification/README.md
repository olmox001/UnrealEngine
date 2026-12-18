# Intel Metal compatibility qualification

## Branch scope

Unofficial Intel Mac port for UE 5.9, based on `release`. AMD64 refers to
the CPU instruction set. The test GPU is specifically the AMD Radeon Pro
5500M, Metal GPU family Mac2, using `METAL_SM5`. Apple Silicon is not the
target of this port. There is no new driver or alternative renderer.

### What the changes cover

- Keep Epic's shader converter and preserve the conservative path when
  derivative metadata is missing. The opt-in compute path passes the
  derivative result to Metal and includes the switch in the material key.
- Use the register path for TSR and two single-wave half-tiles for the
  affected Nanite quad scatter permutation. The dispatch tile stays 8x8.
- Keep the separate legacy buffer-atomic capability. This is not native
  image atomic support and does not turn SM5 into SM6.

### Qualification boundary

On the target Radeon, derivative probes exercised both outcomes. Readback
of the scatter workload found no duplicate or missing coordinates in the
tested frames, including edges. A VSM versus classic-shadow control was
also tested. These are focused checks, not certification of the renderer.
ARM64 exclusions were checked in source and in the signed binaries, not by
running an Apple Silicon machine.

Full-scene Nanite versus reduced fallback still differs. The Triangles
visualizer has a known crash; avoid it. Full VSM coverage, broad plugin
testing, inline hardware RT, Path Tracer and Shipping visual validation
remain open. The separate Groom qualification project, assets, diagnostic
plugin and unrestricted test overrides are not part of this branch. Do not
enable platform capabilities globally or run destructive test fixtures
against production content.

### Opt-in Hair Strands in the Mac editor

The source on this branch, including its changes, is licensed for use only
as Licensed Technology under the [included Unreal Engine agreement](../../../../../LICENSE.md).

This is an editor-only profile, not a change to the global Mac shader
platform or a switch to another renderer. It uses Epic's normal shader
platform registry, hair permutations, binding, visibility and Niagara
solver. It does not rewrite assets or install a separate solver.

To exercise the tested path after rebuilding the Mac editor:

1. Enable the project's normal Groom and Niagara dependencies and compute
   skin cache. Use an actual strand LOD, its matching skeletal mesh binding
   and a suitable physics asset. For simulation, enable the authored solver
   for the relevant hair group. A cards-only LOD is a separate fallback.
   In the [MetaHuman pipeline](../../../../Plugins/MetaHuman/MetaHumanCharacter/Source/MetaHumanDefaultEditorPipeline/Private/Item/MetaHumanGroomEditorPipeline.cpp),
   Medium and Low set both decimation fractions to zero, High takes the LOD1
   fractions and Cinematic skips this optimization. Inspect the built asset
   and its LOD mapping; changing a platform flag cannot restore missing data.
2. Copy [the scoped profile](Profiles/DataDrivenPlatformInfo.IntelMac2Groom.ini)
   to `<Project>/Platforms/Mac/Config/DataDrivenPlatformInfo.IntelMac2Groom.ini`.
   Do not rename it to `DataDrivenPlatformInfo.ini`. An existing standard
   project platform file takes precedence.
3. Launch the editor with the project and
   `-metal -metalsm5 -metalprivateheaps -noraytracing -IntelMac2Groom`.
   The explicit project file and switch are both required. To return to
   stock selection, omit `-IntelMac2Groom` and restart. Do not purge caches.

The device check is deliberately narrow: an Intel x86-64 Mac, default
Radeon Pro 5500M with Mac2 and Metal 3 support, the tested sample counts,
tier-2 argument buffers and no second discrete device. SM6, NullRHI and
unrecognized profiles are not accepted. Ordinary project and asset settings
still apply. A positive setting alone is not evidence of strand rendering.

The hardware test used two fresh editor processes with the same profile
and project contents. With no opt-in, cards remained supported and strand
geometry was unavailable. With the opt-in, the saved MetaHuman test scene
reopened without a diagnostic plugin. GPU readback verified hair visibility,
depth and the built-in Niagara spring solver on 780 guides (6,240 nodes).
The motion test ran at a fixed 30 Hz with the stock hair buffer-swap
setting and no Hair Strands console override. This does not certify
arbitrary grooms, automatic LOD transitions, packaged game support or
collision accuracy. In separate contact tests, eight near-root nodes on
five guides remained inside the head collision proxy. No character data
or diagnostic project is distributed.

### Installed-editor check, 2026-12-15

The test installation used the normal editor module path. Its exact
build-specific SHA-256 identities are recorded here for diagnostics,
not as a promise of identical hashes from a different toolchain:

- Universal `libUnrealEditor-Core.dylib`: `6b9ac6b4f19ecd0c0913036b7cfafb92cff528ec360ab1a6c02844ad8c2f73dc`.
- x86-64 slice: `9ae2fd215d726beaa842c6bacb457b5e8ac2c4406b1795e4dbfecb12bd188aad`.
- arm64 slice: `705f795ecf18e8b17d727806f3691b5fc8277579c2f08c77ab1bb567891c22b5`, byte-identical to the backup.

The unchanged link reproduced all 31 checked Intel sections when the
additional RPATH was applied after linking. The candidate retained all
10,242 exports, loader paths and dependencies. Both slices passed local
signature checks. This is an unofficial build, not an Epic-signed update.
Twenty registry controls passed on the thin and signed universal images,
including missing, invalid and conflicting profiles. Both editor processes
mapped the installed Core image by file identity and digest.

The active run captured 45 movement ticks. Compared with the earlier
strand reference, normalized RMS was 0.00170 across 921,600 pixels
and 0.00404 over hair. The closer negative control (cards or no hair)
differed by 0.08548 over hair. These are scene-specific checks, not
a frame-rate benchmark. They reused existing caches; no new live shader
worker was observed. No change was made to the worker executable or its
Core library for this feature.

Peak RMS tip displacement was 0.152 mm in solver space relative to
the static sample. Eight of 4,680 mobile nodes lay below the sampled skin
surface at rest and in motion. The largest projected residual was <1.574 mm;
36 to 37 edge cases remained indeterminate. This is an open surface sample,
not a closed-mesh test. None of the confirmed penetrations was at a tip.

The editor profile does not change standalone Development, DebugGame or
Shipping. Earlier Development and DebugGame sample-map captures matched;
they did not include this hair profile. Shipping has no validated image.
The test harnesses below are not installation steps. In particular:

- The legacy Groom gate selects Medium assembly quality; it cannot establish
  that an output actually contains strand data. Both Groom and Nanite gates
  remove actors in test levels. Use disposable projects only.
- The historical integrated-build installer references an earlier Core
  artifact. Do not use it to update this module. Rebuild the editor from
  the matching sources instead.

## Historical test notes

The following describes the earlier baseline, not current blockers.

Experimental, opt-in Radeon Pro 5500M / Mac2 path. Not an Epic-supported configuration.
Run the native GPU probes with UE_ENGINE_DIR pointing to an installed matching
engine; run-probes.sh checks actual GPU readbacks. The 64-bit image atomic is
not advertised: the Nanite alternative uses aligned buffer atomics and a
qualified alias texture. The normal Metal path is unchanged by default.

VisualGate.py is a startup script for an isolated editor project with
/Game/IntelQualification/SmokeMap and IntelCharacter fixtures and their
dependencies. It removes only known fixture actors, changes preview material
to Editable, and captures body, face, and controlled emissive-light A/B
screenshots. It is not intended for use in production projects. Set SM5,
software Lumen, distance fields, and disable Nanite and VSM for this baseline.
The emissive comparison used a neutral wall region in those screenshots.

Observed on Radeon Pro 5500M: preview face and body rendered; missing cloud
face rig and high-resolution textures blocked assembly at that stage.
Software Lumen illuminated neutral walls from an emissive panel without direct
lights, hardware RT, or screen tracing; disabling Lumen removed the bounce.
This does not qualify every Lumen feature. Full Nanite engine integration,
hardware RT integration, VSM, groom rendering, runtime/cook, and complete
plugin functionality require further validation.

audit-plugins-v2.py takes the engine path and the log directory. It reports
Mach-O architecture and loading evidence, not functional support.


### Parallel render pass residency and shader startup

On the Mac2 Nanite profile, global/material shader compilation completed, but
the first parallel depth prepass asserted in FMetalCommandEncoder::UseResources.
A parallel child deliberately has no owned FMetalCommandBuffer. The residency
hold now borrows the parent buffer for the lifetime of the parallel pass; a
buffer-local critical section protects deduplication and retention by concurrent
children. The original child submission/ownership rules remain unchanged.

Build verification: Intel MetalRHI editor and Development units rebuilt and
linked; all 102 externally exported MetalRHI symbols match the previous
installed module. Shipping and DebugGame runtime links also completed.
Subsequent Nanite hardware and compute frames rendered; the reduced
fallback comparison still differs as noted above.

The shader format version and shader sources are unchanged by this RHI-only
fix. Preserve the existing DDC rather than invalidate it on restart. The
ordinary installed editor uses ZenLocal, while earlier Nanite qualification
runs used a separate filesystem Local store. Unreal's existing DDC graph
syntax can read both for a subsequent qualification run:
\`-DDC=(Local,ZenLocal) -LocalDataCachePath=<existing qualification cache>\`.
Do not reuse incompatible profile shader maps or clear the current cache.
A static 35% splash percentage alone is not proof of a hang: screenshots of
the ordinary editor showed 2727, 2576, then 2294 outstanding shaders, with
active DXC/Metal worker stacks and recently updated job batches.

## Check a source / module build / installation before a Mac update

Keep the Git source checkout, module build and canonical installation as
separate roles of one build chain. The source-parity checker reads selected
files and Git blobs; it does not stage files, change branches, rebuild,
clear DDC or replace a loaded binary. Supply the exact candidate or published
commit, not a movable branch label:

    python3 VerifyIntelSourceParity.py --source /path/to/source \
      --module-build /path/to/module-build --installed /path/to/UE_5.9 \
      --git-ref <40-character-commit>

The report distinguishes paths missing from a sparse checkout, source matching
across copies but not yet in Git, and actual mismatches. Use --path to inspect
only specified Engine-relative files, or --self-test for the offline checks.
Source parity is not qualification of signed Mach-O slices, loaded modules,
the renderer, or a packaged game. Before installing anything, separately pin
the module and runtime receipts, verify x86_64 and unchanged arm64 content,
and avoid replacing files mapped by a running editor.

## Preserved Intel SM5 source checkpoint (editor rebuild pending)

This checkpoint preserves the Radeon Mac2, Intel x86_64, Metal SM5 sources and
fixture tools without making new default platform capabilities available.
The Nanite coverage pair operates only on the opt-in legacy VS/PS path with the
required buffer-atomic and bindless checks. It forwards the incoming coverage
mask without replacing Epic's rasterizer. It is not a Triangles visualizer
fix or a claim of software or hardware ray tracing on this GPU.

The official editor and ShaderCompileWorker x86 slices had the coverage
markers and valid signatures on the Intel test machine. ARM64 did not have
those markers. Historical scoped GPU readback passed (receipt SHA-256
6f7a7a30c4141867ddc2f952e59ff400895e1483473926828afbe8f726cae4e0),
but the pure hardware resume condition was not met in a separate run and the
VSM A/B reported an out-of-range physical page. Keep those cases open;
do not use a built module or a visible Nanite fallback as proof of them.

The separate Intel RigVM reroute-index change is preserved as source for
regression work only. Test a genuine duplicated MetaHuman face rig with the
same original pins and links, and a broken-link negative, before promoting a
new editor binary. The opt-in Groom selector was compiled for x86; it requires
the exact project profile and launch options described above. Neither a
source match nor an enabled plugin qualifies Strand simulation in a game.

Tools and device-specific sample profiles in this directory are diagnostics
only. They were not added to the global engine platform config. Preserve the
current editor and build cache. Before the eventual rebuild, pin the source,
compiler worker and module receipts, build without modifying mapped dylibs,
and confirm the installed binary slices and the real editor/readback.

## First-open shader prebuild for the next Intel SM5 release

The Apple Metal shader compiler and UE ShaderCompileWorkers compile on the CPU.
Metal SM5 is the Radeon GPU target, not a GPU compilation mode. Metal pipeline
creation, driver execution and editor preview are separate measurements.

Use the read-only PlanInitialSM5ShaderDDC.py tool to prepare stock Unreal
argument arrays for the full DDC producer and two first-open comparisons:

    python3 PlanInitialSM5ShaderDDC.py --engine /path/to/UE_5.9 \
      --module-build /path/to/matching/module-build \
      --project /path/to/authorized/Project.uproject --trial FirstOpenA

The producer uses DerivedDataCache -fill -Dev -AllowCommandletRendering
-TargetPlatform=All, with Epic's installed pak plus a staged project cache.
Keep all mounted assets/maps and configured target formats in scope; report
stock exclusions or absent SDKs, rather than calling incomplete coverage a
pass. The host uses the Intel Metal SM5 path. Only request the optional
intel-mac2-sm5-groom profile if the exact project opt-in file already exists,
with no conflicting standard platform file. That option is not a global
capability or a shipping target change.

Run later in a real free slot: record package/target/format coverage and a
normal producer exit, verified pak size/SHA, exact engine/profile and worker,
and the number of jobs/misses at startup. Compare the same first usable map
and tool endpoint with and without the staged pak, each with a separate
empty writable cache and no asset or settings differences. Each trial store is
an inline FileSystem configuration, not an InstalledLocal alias: the latter
inherits global path overrides and cannot ensure an isolated cold start.
Reject a run if the native log does not show the named store and exactly the
expected writable path, if the requested pak did not mount, or if the graph
fell back to another store. Pin the actual x86 MetalShaderFormat slices used
by the editor and ShaderCompileWorker along with the content/profile. Do not
promote a pak solely because it exists or claim a speedup before measuring one.
Keep cache housekeeping and PSO measurement separate. The planner does not
start a process, change project settings, or execute the approval-sensitive
build, benchmark or cache deployment for you.
