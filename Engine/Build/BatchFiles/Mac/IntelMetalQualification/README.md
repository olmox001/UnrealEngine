# Intel Metal compatibility qualification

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
