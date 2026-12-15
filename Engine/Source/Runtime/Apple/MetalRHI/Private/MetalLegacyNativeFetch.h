// Metal 3 native vertex fetch for the Mac SM5 MSC shader ABI.
#pragma once
#include "MetalRHIPrivate.h"
inline bool IsMetalNativeVertexFetchEnabled()
{
#if PLATFORM_MAC && METAL_USE_METAL_SHADER_CONVERTER
    return IsMetalBindlessEnabled() && GMaxRHIShaderPlatform == SP_METAL_SM5;
#else
    return false;
#endif
}
