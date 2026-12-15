// Experimental Metal Mac2 Nanite visibility buffer compatibility.
#pragma once
#include "DataDrivenShaderPlatformInfo.h"

// A separately qualified buffer capability, never native image atomics.
// Only an explicit SM5 Nanite profile opts into this path.
inline bool SupportsLegacyMetalNaniteBufferAtomics(const FStaticShaderPlatform Platform)
{
    return Platform == SP_METAL_SM5 && FDataDrivenShaderPlatformInfo::IsValid(Platform)
        && FDataDrivenShaderPlatformInfo::GetSupportsNanite(Platform)
        && !FDataDrivenShaderPlatformInfo::GetSupportsUInt64ImageAtomics(Platform)
        && FDataDrivenShaderPlatformInfo::GetSupportsBindless(Platform);
}
