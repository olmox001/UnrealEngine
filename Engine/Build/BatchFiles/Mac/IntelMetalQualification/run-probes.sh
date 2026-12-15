#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p Build Reports
E="${UE_ENGINE_DIR:?Set UE_ENGINE_DIR to the Unreal Engine directory}"
D="$E/Source/ThirdParty/ShaderConductor/ShaderConductor/External/DirectXShaderCompiler/include/dxc"
H="$E/Source/ThirdParty/Apple/MetalShaderConverter/include/metal_irconverter"
R="$E/Source/ThirdParty/Apple/MetalShaderConverter/include/metal_irconverter_runtime"
DL="$E/Binaries/ThirdParty/ShaderConductor/Mac"; IL="$E/Binaries/ThirdParty/Apple/MetalShaderConverter/Mac"
for test in Atomic64BufferProbe Atomic64DualDescriptorProbe Atomic64PaddedDescriptorProbe Atomic64FragmentDescriptorProbe NaniteAtomic64HelperProbe NaniteAtomic64FragmentHelperProbe NaniteAtomic64ClearProbe Atomic32ImageProbe Atomic32ArrayProbe; do
    /usr/bin/xcrun clang++ -std=c++17 -fobjc-arc -I"$D" -I"$H" -I"$R" "Tests/$test.mm" "$DL/libdxcompiler.dylib" "$IL/libmetalirconverter.dylib" -framework Metal -framework Foundation -Wl,-rpath,"$DL" -Wl,-rpath,"$IL" -o "Build/$test"
    "Build/$test" 2>&1 | tee "Reports/regression-$test.log"
done
/usr/bin/swift Tests/HairMSAAProbe.swift 2>&1 | tee Reports/regression-hair-msaa.log
echo REGRESSION_SUITE_PASS
