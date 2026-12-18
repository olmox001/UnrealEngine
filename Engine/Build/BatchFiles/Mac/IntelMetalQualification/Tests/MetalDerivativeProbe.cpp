// Verify the Epic DXC metadata actually used by the Metal SM5 Mac2 path.
// This is a compiler contract test, not a substitute for a rendered frame.
#include <ShaderConductor/ShaderConductor.hpp>
#include "dxc/dxcapi.h"
#include "dxc/DXIL/DxilConstants.h"
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

struct FUE5CustomData
{
    uint32_t FourCC;
    uint64_t Data;
};

template <class T>
struct TDxcObject
{
    T* Ptr = nullptr;
    TDxcObject() = default;
    TDxcObject(const TDxcObject&) = delete;
    TDxcObject& operator=(const TDxcObject&) = delete;
    ~TDxcObject() { if (Ptr) Ptr->Release(); }
    T* operator->() const { return Ptr; }
};

static bool CheckBlob(IDxcUtils* Utils, DxcBuffer Dxil, bool UsesDerivatives, const char* Route)
{
    void* Part = nullptr;
    uint32_t Size = 0;
    if (FAILED(Utils->GetDxilContainerPart(&Dxil, DXC_PART_PRIVATE_DATA, &Part, &Size)) ||
        !Part || Size != sizeof(FUE5CustomData))
    {
        return false;
    }
    FUE5CustomData Info{};
    std::memcpy(&Info, Part, sizeof(Info));
    if (Info.FourCC != DXC_PART_FEATURE_INFO) return false;
    const bool Observed = (Info.Data & hlsl::DXIL::OptFeatureInfo_UsesDerivatives) != 0;
    std::printf("METAL_%s_DERIVATIVE expected=%d observed=%d PRIV=%u\n", Route, UsesDerivatives, Observed, Size);
    return Observed == UsesDerivatives;
}

static bool CheckCase(bool UsesDerivatives)
{
    TDxcObject<IDxcCompiler3> Compiler;
    TDxcObject<IDxcUtils> Utils;
    if (FAILED(DxcCreateInstance(CLSID_DxcCompiler, IID_PPV_ARGS(&Compiler.Ptr))) ||
        FAILED(DxcCreateInstance(CLSID_DxcUtils, IID_PPV_ARGS(&Utils.Ptr))))
    {
        return false;
    }

    std::string Hlsl =
        "RWStructuredBuffer<float> Output:register(u0);\n"
        "[numthreads(8,8,1)]void Main(uint3 id:SV_DispatchThreadID){"
        "float v=sin((float)id.x);Output[id.y*8+id.x]=";
    Hlsl += UsesDerivatives ? "ddx(v);}" : "v;}";
    DxcBuffer Input{Hlsl.c_str(), Hlsl.size(), DXC_CP_UTF8};
    LPCWSTR Args[] = {L"-T", L"cs_6_6", L"-E", L"Main", L"-O3"};
    TDxcObject<IDxcResult> Result;
    HRESULT Status = E_FAIL;
    if (FAILED(Compiler->Compile(&Input, Args, 5, nullptr, IID_PPV_ARGS(&Result.Ptr))) ||
        FAILED(Result->GetStatus(&Status)) || FAILED(Status))
    {
        return false;
    }

    TDxcObject<IDxcBlob> Blob;
    if (FAILED(Result->GetResult(&Blob.Ptr))) return false;
    DxcBuffer Dxil{Blob->GetBufferPointer(), Blob->GetBufferSize(), 0};
    if (!CheckBlob(Utils.Ptr, Dxil, UsesDerivatives, "DXC")) return false;

    // Exercise the same ShaderConductor route used by MetalCompileShaderMSC.
    using SC = ShaderConductor::Compiler;
    SC::SourceDesc Source{};
    Source.source = Hlsl.c_str();
    Source.fileName = "MacIntelDerivative.hlsl";
    Source.entryPoint = "Main";
    Source.stage = ShaderConductor::ShaderStage::ComputeShader;
    SC::TargetDesc Target{};
    Target.language = ShaderConductor::ShadingLanguage::Dxil;
    SC::Options Options{};
    Options.shaderModel = {6, 6};
    Options.optimizationLevel = 3;
    auto ScResult = SC::Compile(Source, Options, Target);
    if (ScResult.hasError || !ScResult.target.Size()) return false;
    DxcBuffer ScDxil{ScResult.target.Data(), ScResult.target.Size(), 0};
    return CheckBlob(Utils.Ptr, ScDxil, UsesDerivatives, "SC");
}

int main()
{
    if (!CheckCase(false) || !CheckCase(true)) return 1;
    std::puts("METAL_DXC_DERIVATIVE_PASS");
    std::puts("METAL_SC_DERIVATIVE_PASS");
    return 0;
}
