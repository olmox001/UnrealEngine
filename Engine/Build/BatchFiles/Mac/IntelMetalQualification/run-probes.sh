#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p Build Reports
E="${UE_ENGINE_DIR:?Set UE_ENGINE_DIR to the Unreal Engine directory}"
D="$E/Source/ThirdParty/ShaderConductor/ShaderConductor/External/DirectXShaderCompiler/include/dxc"
H="$E/Source/ThirdParty/Apple/MetalShaderConverter/include/metal_irconverter"
R="$E/Source/ThirdParty/Apple/MetalShaderConverter/include/metal_irconverter_runtime"
DL="$E/Binaries/ThirdParty/ShaderConductor/Mac"; IL="$E/Binaries/ThirdParty/Apple/MetalShaderConverter/Mac"
/usr/bin/xcrun clang++ -std=c++17 -I"$D/.." -I"$E/Source/ThirdParty/ShaderConductor/ShaderConductor/Include" Tests/MetalDerivativeProbe.cpp "$DL/libShaderConductor.dylib" "$DL/libdxcompiler.dylib" -Wl,-rpath,"$DL" -o Build/MetalDerivativeProbe
Build/MetalDerivativeProbe 2>&1 | tee Reports/regression-MetalDerivativeProbe.log
for test in Atomic64BufferProbe Atomic64DualDescriptorProbe Atomic64PaddedDescriptorProbe Atomic64FragmentDescriptorProbe NaniteAtomic64HelperProbe NaniteAtomic64FragmentHelperProbe NaniteAtomic64ClearProbe Atomic32ImageProbe Atomic32ArrayProbe NativeVertexFetchProbe InactiveVertexFetchProbe; do
    /usr/bin/xcrun clang++ -std=c++17 -fobjc-arc -I"$D" -I"$H" -I"$R" "Tests/$test.mm" "$DL/libdxcompiler.dylib" "$IL/libmetalirconverter.dylib" -framework Metal -framework Foundation -Wl,-rpath,"$DL" -Wl,-rpath,"$IL" -o "Build/$test"
    "Build/$test" 2>&1 | tee "Reports/regression-$test.log"
done
# Exercise the exact installed UE helper block, including divergent lanes.
# Mode 4 is already exercised by NativeVertexFetchProbe above.
for mode in 1 2 3 12 13 14 15; do
    UE_WAVE_PROBE_ONLY=1 UE_WAVE_PROBE_MODE="$mode" Build/NativeVertexFetchProbe 2>&1 | tee "Reports/regression-wave-mode-$mode.log"
done
/usr/bin/swift Tests/HairMSAAProbe.swift 2>&1 | tee Reports/regression-hair-msaa.log
echo REGRESSION_SUITE_PASS
