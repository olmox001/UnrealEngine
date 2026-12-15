#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include "dxcapi.h"
#include "metal_irconverter.h"
#define IR_PRIVATE_IMPLEMENTATION
#include "metal_irconverter_runtime.h"
#include <cstdio>
#include <cstring>
#include <vector>

static const char* source=R"HLSL(
[RootSignature("RootFlags(CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED)")]
#define UlongType uint64_t
uint GetLegacyMetalPixelIndex(RWTexture2D<UlongType> OutBuffer, uint2 PixelPos)
{
    uint Width, Height;
    OutBuffer.GetDimensions(Width, Height);
    const uint RowStride = (Width + 31u) & ~31u;
    return PixelPos.y * RowStride + PixelPos.x;
}

void WritePixelLegacyMetal(RWTexture2D<UlongType> OutBuffer, uint DescriptorIndex,
    uint PixelValue, uint2 PixelPos, uint DepthInt)
{
    RWStructuredBuffer<uint64_t> Alias = ResourceDescriptorHeap[DescriptorIndex];
    InterlockedMax(Alias[GetLegacyMetalPixelIndex(OutBuffer, PixelPos)],
        (uint64_t(DepthInt) << 32) | uint64_t(PixelValue));
}

[numthreads(32,1,1)]
void Main(uint3 id:SV_DispatchThreadID)
{
    RWTexture2D<UlongType> OutVisBuffer64 = ResourceDescriptorHeap[0];
    uint w,h;OutVisBuffer64.GetDimensions(w,h);
    uint2 xy=uint2(id.x % w,(id.x/w)%h);
    uint depth=id.x;
    WritePixelLegacyMetal(OutVisBuffer64,0,8320-id.x,xy,depth);
}

)HLSL";
int main(){
 @autoreleasepool {
    IDxcCompiler3* compiler=nullptr;
    HRESULT hr=DxcCreateInstance(CLSID_DxcCompiler,__uuidof(IDxcCompiler3),reinterpret_cast<void**>(&compiler));
    if(FAILED(hr)||!compiler){fprintf(stderr,"DXC init %x\n",unsigned(hr));return 1;}
    DxcBuffer in{source,strlen(source),DXC_CP_UTF8};
    LPCWSTR args[]={L"-T",L"cs_6_6",L"-E",L"Main",L"-O3"};
    IDxcResult* result=nullptr;
    hr=compiler->Compile(&in,args,5,nullptr,__uuidof(IDxcResult),reinterpret_cast<void**>(&result));
    if(FAILED(hr)||!result){fprintf(stderr,"DXC invocation failed\n");return 2;}
    IDxcBlobUtf8* errors=nullptr;
    result->GetOutput(DXC_OUT_ERRORS,__uuidof(IDxcBlobUtf8),reinterpret_cast<void**>(&errors),nullptr);
    if(errors&&errors->GetStringLength())fprintf(stderr,"%s\n",errors->GetStringPointer());
    HRESULT status;result->GetStatus(&status);
    if(FAILED(status))return 3;
    IDxcBlob* blob=nullptr;
    result->GetOutput(DXC_OUT_OBJECT,__uuidof(IDxcBlob),reinterpret_cast<void**>(&blob),nullptr);
    if(!blob)return 4;
    printf("DXIL_NANITE_LEGACY_ATOMIC64_HELPER_COMPILE_PASS bytes=%zu\n",blob->GetBufferSize());fflush(stdout);
    IRCompiler* ir=IRCompilerCreate();
    IRCompilerSetMinimumGPUFamily(ir,IRGPUFamilyMetal3);
    IRCompilerSetMinimumDeploymentTarget(ir,IROperatingSystem_macOS,"15.0.0");
    IRCompilerSetEntryPointName(ir,"Main");
    IRObject* input=IRObjectCreateFromDXIL(static_cast<const uint8_t*>(blob->GetBufferPointer()),blob->GetBufferSize(),IRBytecodeOwnershipCopy);
    IRError* error=nullptr;
    IRObject* output=IRCompilerAllocCompileAndLink(ir,"Main",input,&error);
    if(!output){fprintf(stderr,"MSC_NANITE_LEGACY_ATOMIC64_HELPER_COMPILE_FAIL code=%u\n",error?IRErrorGetCode(error):0);return 5;}
    IRMetalLibBinary* binary=IRMetalLibBinaryCreate();
    if(!IRObjectGetMetalLibBinary(output,IRShaderStageCompute,binary))return 6;
    size_t bytes=IRMetalLibGetBytecodeSize(binary);
    std::vector<uint8_t> data(bytes);
    IRMetalLibGetBytecode(binary,data.data());
    printf("MSC_NANITE_LEGACY_ATOMIC64_HELPER_COMPILE_PASS bytes=%zu\n",bytes);fflush(stdout);
    id<MTLDevice> gpu=nil;
    for(id<MTLDevice> d in MTLCopyAllDevices())if([d.name containsString:@"Radeon"])gpu=d;
    if(!gpu)return 7;
    NSError* err=nil;
    dispatch_data_t dd=dispatch_data_create(data.data(),data.size(),dispatch_get_global_queue(QOS_CLASS_DEFAULT,0),DISPATCH_DATA_DESTRUCTOR_DEFAULT);
    id<MTLLibrary> lib=[gpu newLibraryWithData:dd error:&err];
    if(!lib){fprintf(stderr,"MSC_LIBRARY_FAIL %s\n",err.localizedDescription.UTF8String);return 8;}
    printf("MSC_LIBRARY_PASS device=%s functions=%s\n",gpu.name.UTF8String,lib.functionNames.description.UTF8String);fflush(stdout);
    id<MTLFunction> f=[lib newFunctionWithName:@"Main"];
    if(!f)return 9;
    id<MTLComputePipelineState> ps=[gpu newComputePipelineStateWithFunction:f error:&err];
    if(!ps){fprintf(stderr,"MSC_PIPELINE_FAIL %s\n",err.localizedDescription.UTF8String);return 10;}
    printf("MSC_NANITE_LEGACY_ATOMIC64_HELPER_PIPELINE_PASS maxThreads=%lu\n",(unsigned long)ps.maxTotalThreadsPerThreadgroup);
    id<MTLBuffer> resultBuffer=[gpu newBufferWithLength:96*32*8 options:MTLResourceStorageModePrivate];
    id<MTLBuffer> table=[gpu newBufferWithLength:sizeof(IRDescriptorTableEntry) options:MTLResourceStorageModeShared];
    id<MTLCommandQueue> queue=[gpu newCommandQueue];
    if(!resultBuffer||!table||!queue)return 12;
    const NSUInteger rowBytes=96*8;
    if(rowBytes % [gpu minimumLinearTextureAlignmentForPixelFormat:MTLPixelFormatRG32Uint])return 15;
    MTLTextureDescriptor* td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRG32Uint width:65 height:32 mipmapped:NO];
    td.usage=MTLTextureUsageShaderRead|MTLTextureUsageShaderWrite;td.storageMode=MTLStorageModePrivate;
    id<MTLTexture> tex=[resultBuffer newTextureWithDescriptor:td offset:0 bytesPerRow:rowBytes];
    if(!tex){fprintf(stderr,"LINEAR_ALIAS_UNAVAILABLE\n");return 16;}
    NSError* readError=nil;
    NSString* readSrc=@"#include <metal_stdlib>\nusing namespace metal;\nkernel void readAlias(texture2d<uint,access::read> t [[texture(0)]],device uint2* out [[buffer(0)]],uint2 p [[thread_position_in_grid]]){out[p.y*65+p.x]=t.read(p).xy;}";
    id<MTLLibrary> rl=[gpu newLibraryWithSource:readSrc options:nil error:&readError];
    if(!rl){fprintf(stderr,"READ_LIB_FAIL %s\n",readError.localizedDescription.UTF8String);return 17;}
    id<MTLComputePipelineState> rps=[gpu newComputePipelineStateWithFunction:[rl newFunctionWithName:@"readAlias"] error:&readError];
    id<MTLBuffer> readback=[gpu newBufferWithLength:resultBuffer.length options:MTLResourceStorageModeShared];
    if(!rps||!readback)return 18;
    memset(readback.contents,0xff,readback.length);
    memset(table.contents,0,table.length);
    IRBufferView view{};view.buffer=resultBuffer;view.bufferSize=resultBuffer.length;view.typedBuffer=false;
    IRDescriptorTableSetBufferView((IRDescriptorTableEntry*)table.contents,&view);
    ((IRDescriptorTableEntry*)table.contents)->textureViewID=tex.gpuResourceID._impl;
    uint64_t address=table.gpuAddress;
    id<MTLCommandBuffer> cb=[queue commandBuffer];
    id<MTLBlitCommandEncoder> clear=[cb blitCommandEncoder];[clear fillBuffer:resultBuffer range:NSMakeRange(0,resultBuffer.length) value:0];[clear endEncoding];
    id<MTLComputeCommandEncoder> ce=[cb computeCommandEncoder];[ce setComputePipelineState:ps];
    [ce setBuffer:table offset:0 atIndex:0];[ce useResource:tex usage:MTLResourceUsageRead|MTLResourceUsageWrite];
    [ce useResource:table usage:MTLResourceUsageRead];
    [ce useResource:resultBuffer usage:MTLResourceUsageRead|MTLResourceUsageWrite];
    [ce dispatchThreadgroups:MTLSizeMake(260,1,1) threadsPerThreadgroup:MTLSizeMake(32,1,1)];[ce endEncoding];
    ce=[cb computeCommandEncoder];[ce setComputePipelineState:rps];[ce setTexture:tex atIndex:0];[ce setBuffer:readback offset:0 atIndex:0];
    [ce dispatchThreads:MTLSizeMake(65,32,1) threadsPerThreadgroup:MTLSizeMake(8,4,1)];[ce endEncoding];
    [cb commit];[cb waitUntilCompleted];
    if(cb.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"NANITE_LEGACY_ATOMIC64_HELPER_GPU_FAIL %s\n",cb.error.localizedDescription.UTF8String);return 13;}
    const uint32_t* values=(const uint32_t*)readback.contents;

    for(uint32_t i=0;i<2080;i++){
        uint32_t winner=i+6240;
        if(values[2*i]!=8320-winner||values[2*i+1]!=winner){
            fprintf(stderr,"NANITE_LEGACY_ATOMIC64_HELPER_MISMATCH %u %u %u\n",i,values[2*i],values[2*i+1]);return 19;
        }
    }
    printf("NANITE_LEGACY_ATOMIC64_HELPER_PASS contenders=8320 pixels=2080 GPU_ms=%g\n",(cb.GPUEndTime-cb.GPUStartTime)*1000.0);
    IRMetalLibBinaryDestroy(binary);IRObjectDestroy(output);IRObjectDestroy(input);IRCompilerDestroy(ir);
    blob->Release();if(errors)errors->Release();result->Release();compiler->Release();
    return 0;
 }
}
