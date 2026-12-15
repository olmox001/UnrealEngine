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
plugin and temporary test profile are not part of this branch. Do not
enable platform capabilities globally or run destructive test fixtures
against production content.

The earlier qualification notes below are retained as historical context.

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
CompareEmissiveBounce.swift checks the neutral wall region in those screenshots.

Observed on Radeon Pro 5500M: preview face and body rendered; missing cloud
face rig and high-resolution texture sources block final character assembly.
Software Lumen illuminated neutral walls from an emissive panel without direct
lights, hardware RT, or screen tracing; disabling Lumen removed the bounce.
This does not qualify every Lumen feature. Full Nanite engine integration,
hardware RT integration, VSM, groom rendering, runtime/cook, and complete
plugin functionality require further validation.

audit-plugins-v2.py takes the engine path and the log directory. It reports
Mach-O architecture and loading evidence, not functional support.


## Parallel render pass residency and shader startup

On the Mac2 Nanite profile, global/material shader compilation completed, but
the first parallel depth prepass asserted in FMetalCommandEncoder::UseResources.
A parallel child deliberately has no owned FMetalCommandBuffer. The residency
hold now borrows the parent buffer for the lifetime of the parallel pass; a
buffer-local critical section protects deduplication and retention by concurrent
children. The original child submission/ownership rules remain unchanged.

Build verification: Intel MetalRHI editor and Development units rebuilt and
linked; all 102 externally exported MetalRHI symbols match the previous
installed module. Shipping and DebugGame runtime links also completed.
The actual post-fix Nanite frame/visual gate remains to be qualified.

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
