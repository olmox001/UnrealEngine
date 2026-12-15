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
RWStructuredBuffer<uint64_t> Output:register(u0);
[RootSignature("DescriptorTable(UAV(u0))")]
[numthreads(32,1,1)]
void Main(uint3 id:SV_DispatchThreadID) {
    uint64_t value=(uint64_t(id.x)<<32)|uint64_t(1024-id.x);
    InterlockedMax(Output[0],value);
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
    printf("DXIL_ATOMIC64_BUFFER_COMPILE_PASS bytes=%zu\n",blob->GetBufferSize());fflush(stdout);
    IRCompiler* ir=IRCompilerCreate();
    IRCompilerSetMinimumGPUFamily(ir,IRGPUFamilyMetal3);
    IRCompilerSetMinimumDeploymentTarget(ir,IROperatingSystem_macOS,"15.0.0");
    IRCompilerSetEntryPointName(ir,"Main");
    IRObject* input=IRObjectCreateFromDXIL(static_cast<const uint8_t*>(blob->GetBufferPointer()),blob->GetBufferSize(),IRBytecodeOwnershipCopy);
    IRError* error=nullptr;
    IRObject* output=IRCompilerAllocCompileAndLink(ir,"Main",input,&error);
    if(!output){fprintf(stderr,"MSC_ATOMIC64_BUFFER_COMPILE_FAIL code=%u\n",error?IRErrorGetCode(error):0);return 5;}
    IRMetalLibBinary* binary=IRMetalLibBinaryCreate();
    if(!IRObjectGetMetalLibBinary(output,IRShaderStageCompute,binary))return 6;
    size_t bytes=IRMetalLibGetBytecodeSize(binary);
    std::vector<uint8_t> data(bytes);
    IRMetalLibGetBytecode(binary,data.data());
    printf("MSC_ATOMIC64_BUFFER_COMPILE_PASS bytes=%zu\n",bytes);fflush(stdout);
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
    printf("MSC_ATOMIC64_BUFFER_PIPELINE_PASS maxThreads=%lu\n",(unsigned long)ps.maxTotalThreadsPerThreadgroup);
    id<MTLBuffer> resultBuffer=[gpu newBufferWithLength:8 options:MTLResourceStorageModeShared];
    id<MTLBuffer> table=[gpu newBufferWithLength:sizeof(IRDescriptorTableEntry) options:MTLResourceStorageModeShared];
    id<MTLCommandQueue> queue=[gpu newCommandQueue];
    if(!resultBuffer||!table||!queue)return 12;
    memset(resultBuffer.contents,0,resultBuffer.length);memset(table.contents,0,table.length);
    IRBufferView view{};view.buffer=resultBuffer;view.bufferSize=resultBuffer.length;view.typedBuffer=false;
    IRDescriptorTableSetBufferView((IRDescriptorTableEntry*)table.contents,&view);
    uint64_t address=table.gpuAddress;
    id<MTLCommandBuffer> cb=[queue commandBuffer];
    id<MTLComputeCommandEncoder> ce=[cb computeCommandEncoder];[ce setComputePipelineState:ps];
    [ce setBytes:&address length:sizeof(address) atIndex:kIRArgumentBufferBindPoint];
    [ce useResource:table usage:MTLResourceUsageRead];
    [ce useResource:resultBuffer usage:MTLResourceUsageRead|MTLResourceUsageWrite];
    [ce dispatchThreadgroups:MTLSizeMake(32,1,1) threadsPerThreadgroup:MTLSizeMake(32,1,1)];[ce endEncoding];
    [cb commit];[cb waitUntilCompleted];
    if(cb.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"ATOMIC64_BUFFER_GPU_FAIL %s\n",cb.error.localizedDescription.UTF8String);return 13;}
    const uint32_t* values=(const uint32_t*)resultBuffer.contents;
    printf("ATOMIC64_BUFFER_READBACK lo=%u hi=%u\n",values[0],values[1]);
    if(values[0]!=1||values[1]!=1023)return 14;
    printf("ATOMIC64_BUFFER_PASS contenders=1024 GPU_ms=%g\n",(cb.GPUEndTime-cb.GPUStartTime)*1000.0);
    IRMetalLibBinaryDestroy(binary);IRObjectDestroy(output);IRObjectDestroy(input);IRCompilerDestroy(ir);
    blob->Release();if(errors)errors->Release();result->Release();compiler->Release();
    return 0;
 }
}
