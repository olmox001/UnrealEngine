#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include "dxcapi.h"
#include "metal_irconverter.h"
#define IR_PRIVATE_IMPLEMENTATION
#include "metal_irconverter_runtime.h"
#include <vector>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <cstdlib>
#include <cstdint>

static id<MTLLibrary> compile(id<MTLDevice> gpu,const char* src,LPCWSTR target,IRShaderStage stage){
 IDxcCompiler3* dxc=nullptr;
 if(FAILED(DxcCreateInstance(CLSID_DxcCompiler,__uuidof(IDxcCompiler3),(void**)&dxc))) return nil;
 DxcBuffer in{src,strlen(src),DXC_CP_UTF8};
 LPCWSTR args[]={L"-T",target,L"-E",L"Main",L"-O3"};
 IDxcResult* result=nullptr;
 if(FAILED(dxc->Compile(&in,args,5,nullptr,__uuidof(IDxcResult),(void**)&result))) return nil;
 HRESULT status;result->GetStatus(&status);
 if(FAILED(status)){IDxcBlobUtf8* err=nullptr;result->GetOutput(DXC_OUT_ERRORS,__uuidof(IDxcBlobUtf8),(void**)&err,nullptr);fprintf(stderr,"%s\n",err?err->GetStringPointer():"DXC failed");return nil;}
 IDxcBlob* blob=nullptr;result->GetOutput(DXC_OUT_OBJECT,__uuidof(IDxcBlob),(void**)&blob,nullptr);
 IRCompiler* ir=IRCompilerCreate();
 IRCompilerSetMinimumGPUFamily(ir,IRGPUFamilyMetal3);
 IRCompilerSetMinimumDeploymentTarget(ir,IROperatingSystem_macOS,"15.0.0");
 IRCompilerSetStageInGenerationMode(ir,IRStageInCodeGenerationModeUseMetalVertexFetch);
 IRCompilerSetEntryPointName(ir,"Main");
 IRObject* input=IRObjectCreateFromDXIL((const uint8_t*)blob->GetBufferPointer(),blob->GetBufferSize(),IRBytecodeOwnershipCopy);
 IRError* error=nullptr;IRObject* output=IRCompilerAllocCompileAndLink(ir,"Main",input,&error);
 if(!output){fprintf(stderr,"MSC error %u\n",error?IRErrorGetCode(error):0);return nil;}
 IRMetalLibBinary* binary=IRMetalLibBinaryCreate();if(!IRObjectGetMetalLibBinary(output,stage,binary))return nil;
 std::vector<uint8_t> data(IRMetalLibGetBytecodeSize(binary));IRMetalLibGetBytecode(binary,data.data());
 NSError* err=nil;
 auto dd=dispatch_data_create(data.data(),data.size(),dispatch_get_global_queue(QOS_CLASS_DEFAULT,0),DISPATCH_DATA_DESTRUCTOR_DEFAULT);
 id<MTLLibrary> lib=[gpu newLibraryWithData:dd error:&err];
 if(!lib)fprintf(stderr,"library: %s\n",err.localizedDescription.UTF8String);
 IRMetalLibBinaryDestroy(binary);IRObjectDestroy(output);IRObjectDestroy(input);IRCompilerDestroy(ir);blob->Release();result->Release();dxc->Release();
 return lib;
}

// Qualify UE's installed WaveBallot and WaveReadLaneLast implementations,
// rather than creating replacements for them.
static int qualifyExistingWaveHelpers(id<MTLDevice> gpu){
 const char* engine=std::getenv("UE_ENGINE_DIR");
 if(!engine){fprintf(stderr,"UE_ENGINE_DIR missing\n");return 18;}
 const char* overrideSource=std::getenv("UE_WAVE_SHADER_SOURCE");
 std::ifstream input(overrideSource?overrideSource:std::string(engine)+"/Shaders/Public/Platform.ush");
 std::ostringstream stream;stream<<input.rdbuf();
 const std::string platform=stream.str();
 const auto start=platform.find("// Prefix sum of Bits masked");
 const auto end=platform.find("#endif // PLATFORM_SUPPORTS_SM6_0_WAVE_OPERATIONS",start);
 if(start==std::string::npos||end==std::string::npos){fprintf(stderr,"Official helper block missing\n");return 19;}
 std::string src="#define PLATFORM_SUPPORTS_SM6_0_WAVE_OPERATIONS 1\n#define COMPILER_DXC 0\n#define COMPILER_METAL_SHADER_CONVERTER 1\n#define METAL_LEGACY_BUFFER_ATOMIC64 1\n";
 const int mode=std::getenv("UE_WAVE_PROBE_MODE")?std::atoi(std::getenv("UE_WAVE_PROBE_MODE")):4;
 if(mode<0||mode>15)return 18;
 src+="#define PROBE_MODE "+std::to_string(mode)+"\n";
 if(std::getenv("UE_WAVE_FORCE32"))src+="#define PROBE_FORCE32 1\n";
 src+=platform.substr(start,end-start)+ "#endif\n";
 src+=R"HLSL(
 [RootSignature("RootFlags(CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED)")]
 #if PROBE_FORCE32
 [WaveSize(32)]
 #endif
 [numthreads(64,1,1)]
 void Main(uint3 id:SV_DispatchThreadID){
   RWStructuredBuffer<uint> output=ResourceDescriptorHeap[0];
   uint lane=WaveGetLaneIndex(), width=WaveGetLaneCount();
   uint2 odd=0;
   uint last=0xffffffff, divergent=0xffffffff;
   #if PROBE_MODE == 1 || PROBE_MODE == 4
   odd=WaveBallot((lane & 1u)!=0);
   #endif
   #if PROBE_MODE == 2 || PROBE_MODE == 4
   last=WaveReadLaneLast(lane);
   #endif
   #if PROBE_MODE == 3 || PROBE_MODE == 4
   if(lane%3u!=1u && lane<width-1u){
       divergent=WaveReadLaneLast(lane);
   }
   #endif
   #if PROBE_MODE == 5
   last=WaveActiveBitOr(1u << (lane & 31u));
   #elif PROBE_MODE == 6
   last=WaveActiveMax(lane);
   #elif PROBE_MODE == 7
   last=WaveReadLaneAt(lane,width-1);
   #elif PROBE_MODE == 8
   last=WaveReadLaneFirst(lane);
   #elif PROBE_MODE == 9
   last=WaveActiveSum(1u);
   #elif PROBE_MODE == 10
   last=WavePrefixSum(1u);
   #elif PROBE_MODE == 11
   last=WaveActiveAnyTrue(lane==0) ? 1u : 0u;
   #elif PROBE_MODE == 12
   last=WaveActiveCountBits((lane & 1u)!=0);
   #elif PROBE_MODE == 13
   last=WavePrefixCountBits((lane & 1u)!=0);
   #elif PROBE_MODE == 14
   if(lane%3u!=1u && lane<width-1u){
       last=WaveActiveCountBits((lane & 1u)!=0);
   }
   #elif PROBE_MODE == 15
   if(lane%3u!=1u && lane<width-1u){
       last=WavePrefixCountBits((lane & 1u)!=0);
   }
   #endif
   uint b=id.x*6;
   output[b]=lane;output[b+1]=width;output[b+2]=odd.x;
   output[b+3]=odd.y;output[b+4]=last;output[b+5]=divergent;
 }
 )HLSL";
 id<MTLLibrary> lib=compile(gpu,src.c_str(),L"cs_6_6",IRShaderStageCompute);
 if(!lib)return 20;
 NSError* err=nil;
 id<MTLComputePipelineState> ps=[gpu newComputePipelineStateWithFunction:[lib newFunctionWithName:@"Main"] error:&err];
 if(!ps){fprintf(stderr,"WAVE_PIPELINE_FAIL %s\n",err.localizedDescription.UTF8String);return 21;}
 const unsigned count=256;
 id<MTLBuffer> data=[gpu newBufferWithLength:count*6*sizeof(uint32_t) options:MTLResourceStorageModeShared];
 id<MTLBuffer> table=[gpu newBufferWithLength:sizeof(IRDescriptorTableEntry) options:MTLResourceStorageModeShared];
 if(!data||!table)return 22;
 memset(data.contents,0xff,data.length);memset(table.contents,0,table.length);
 IRBufferView view{};view.buffer=data;view.bufferSize=data.length;view.typedBuffer=false;
 IRDescriptorTableSetBufferView((IRDescriptorTableEntry*)table.contents,&view);
 id<MTLCommandQueue> q=[gpu newCommandQueue];
 id<MTLCommandBuffer> cb=[q commandBuffer];
 id<MTLComputeCommandEncoder> ce=[cb computeCommandEncoder];[ce setComputePipelineState:ps];
 [ce setBuffer:table offset:0 atIndex:0];[ce useResource:data usage:MTLResourceUsageWrite];
 [ce dispatchThreadgroups:MTLSizeMake(count/64,1,1) threadsPerThreadgroup:MTLSizeMake(64,1,1)];
 [ce endEncoding];[cb commit];[cb waitUntilCompleted];
 if(cb.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"WAVE_GPU_FAIL %s\n",cb.error.localizedDescription.UTF8String);return 23;}
 const uint32_t* values=(const uint32_t*)data.contents;
 for(unsigned i=0;i<count;i++){
   const uint32_t* v=values+6*i;unsigned lane=v[0],width=v[1];
   if((width!=32&&width!=64)||lane>=width){fprintf(stderr,"WAVE_WIDTH_FAIL %u %u\n",lane,width);return 24;}
   uint64_t expected=0;
   for(unsigned j=0;j<width;j++)if(j&1u)expected|=uint64_t(1)<<j;
   unsigned last=width-2;
   while(last%3u==1u)last--;
   uint32_t divergent=lane%3u!=1u&&lane<width-1u?last:0xffffffffu;
   if(mode!=1&&mode!=4)expected=0;
   if(mode!=3&&mode!=4)divergent=0xffffffffu;
   uint32_t expectedLast=mode==2||mode==4?width-1:0xffffffffu;
   switch(mode){
    case 5:expectedLast=0xffffffffu;break;
    case 6:case 7:expectedLast=width-1;break;
    case 8:expectedLast=0;break;
    case 9:expectedLast=width;break;
    case 10:expectedLast=lane;break;
    case 11:expectedLast=1;break;
    case 12:expectedLast=width/2;break;
    case 13:expectedLast=lane/2;break;
    case 14:case 15:
      if(lane%3u!=1u&&lane<width-1u){
        expectedLast=0;
        for(unsigned j=0;j<(mode==14?width-1:lane);j++)
          if(j%3u!=1u&&(j&1u))expectedLast++;
      }
      break;
   }
   if(v[2]!=uint32_t(expected)||v[3]!=uint32_t(expected>>32)||v[4]!=expectedLast||v[5]!=divergent){
     fprintf(stderr,"WAVE_VALUE_FAIL i=%u lane=%u width=%u ballot=%08x:%08x last=%u divergent=%u expected=%u\n",i,lane,width,v[3],v[2],v[4],v[5],divergent);return 25;
   }
 }
 printf("OFFICIAL_WAVE_HELPERS_PASS mode=%d lanes=%u width=%u GPU_ms=%g\n",mode,count,values[1],(cb.GPUEndTime-cb.GPUStartTime)*1000);
 return 0;
}
int main(){@autoreleasepool{
 id<MTLDevice> gpu=nil;for(id<MTLDevice> d in MTLCopyAllDevices())if([d.name containsString:@"Radeon"])gpu=d;if(!gpu)return 1;
 if(std::getenv("UE_WAVE_PROBE_ONLY"))return qualifyExistingWaveHelpers(gpu);
 const char* vs=R"HLSL(
 struct Out {float4 position:SV_Position;float4 color:COLOR0;};
 [RootSignature("RootFlags(ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT)")]
 Out Main(float2 p:ATTRIBUTE0,float4 c:ATTRIBUTE5){Out o;o.position=float4(p,0,1);o.color=c;return o;}
 )HLSL";
 const char* ps=R"HLSL(
 [RootSignature("RootFlags(ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT)")]
 float4 Main(float4 p:SV_Position,float4 c:COLOR0):SV_Target0{return c;}
 )HLSL";
 id<MTLFunction> vf=[compile(gpu,vs,L"vs_6_6",IRShaderStageVertex) newFunctionWithName:@"Main"];
 id<MTLFunction> pf=[compile(gpu,ps,L"ps_6_6",IRShaderStageFragment) newFunctionWithName:@"Main"];
 if(!vf||!pf)return 2;
 for(MTLVertexAttribute* a in vf.vertexAttributes)printf("ATTRIBUTE %s index=%lu active=%d type=%lu\n",a.name.UTF8String,(unsigned long)a.attributeIndex,a.active,(unsigned long)a.attributeType);
 fflush(stdout);
 MTLVertexDescriptor* vd=[MTLVertexDescriptor vertexDescriptor];
 for(MTLVertexAttribute* a in vf.vertexAttributes)if(a.active){
  unsigned long i=a.attributeIndex;
  if(a.attributeType==MTLDataTypeFloat2){vd.attributes[i].format=MTLVertexFormatFloat2;vd.attributes[i].bufferIndex=30;vd.layouts[30].stride=8;}
  else if(a.attributeType==MTLDataTypeFloat4){vd.attributes[i].format=MTLVertexFormatUChar4Normalized;vd.attributes[i].bufferIndex=29;vd.layouts[29].stride=4;}
  else return 3;
 }
 MTLRenderPipelineDescriptor* pd=[MTLRenderPipelineDescriptor new];pd.vertexFunction=vf;pd.fragmentFunction=pf;pd.vertexDescriptor=vd;pd.colorAttachments[0].pixelFormat=MTLPixelFormatRGBA8Unorm;
 NSError* err=nil;id<MTLRenderPipelineState> pipeline=[gpu newRenderPipelineStateWithDescriptor:pd error:&err];
 if(!pipeline){fprintf(stderr,"PIPELINE_FAIL %s\n",err.localizedDescription.UTF8String);return 4;}
 float vertices[]={-1,-1,3,-1,-1,3};uint8_t colors[]={19,137,231,255,19,137,231,255,19,137,231,255};
 id<MTLBuffer> vb=[gpu newBufferWithBytes:vertices length:sizeof(vertices) options:MTLResourceStorageModeShared];
 id<MTLBuffer> cb=[gpu newBufferWithBytes:colors length:sizeof(colors) options:MTLResourceStorageModeShared];
 MTLTextureDescriptor* td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:32 height:32 mipmapped:NO];td.storageMode=MTLStorageModePrivate;td.usage=MTLTextureUsageRenderTarget;
 id<MTLTexture> tex=[gpu newTextureWithDescriptor:td];id<MTLBuffer> read=[gpu newBufferWithLength:256*32 options:MTLResourceStorageModeShared];
 id<MTLCommandQueue> queue=[gpu newCommandQueue];id<MTLCommandBuffer> cmd=[queue commandBuffer];
 MTLRenderPassDescriptor* pass=[MTLRenderPassDescriptor renderPassDescriptor];pass.colorAttachments[0].texture=tex;pass.colorAttachments[0].loadAction=MTLLoadActionClear;pass.colorAttachments[0].storeAction=MTLStoreActionStore;
 id<MTLRenderCommandEncoder> enc=[cmd renderCommandEncoderWithDescriptor:pass];[enc setRenderPipelineState:pipeline];[enc setVertexBuffer:vb offset:0 atIndex:30];[enc setVertexBuffer:cb offset:0 atIndex:29];
 IRRuntimeDrawPrimitives(enc,MTLPrimitiveTypeTriangle,0,3,1,0);[enc endEncoding];
 id<MTLBlitCommandEncoder> blit=[cmd blitCommandEncoder];[blit copyFromTexture:tex sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0) sourceSize:MTLSizeMake(32,32,1) toBuffer:read destinationOffset:0 destinationBytesPerRow:256 destinationBytesPerImage:8192];[blit endEncoding];[cmd commit];[cmd waitUntilCompleted];
 if(cmd.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"GPU_FAIL %s\n",cmd.error.localizedDescription.UTF8String);return 5;}
 for(unsigned y=0;y<32;y++)for(unsigned x=0;x<32;x++){const uint8_t* p=(const uint8_t*)read.contents+y*256+x*4;if(memcmp(p,colors,4)){fprintf(stderr,"PIXEL_FAIL %u %u %u %u %u %u\n",x,y,p[0],p[1],p[2],p[3]);return 6;}}
 printf("NATIVE_VERTEX_FETCH_PASS pixels=1024 GPU_ms=%g\n",(cmd.GPUEndTime-cmd.GPUStartTime)*1000);
 // A depth-only pipeline reproduces the type of PSO that previously failed in UE.
 MTLRenderPipelineDescriptor* dp=[MTLRenderPipelineDescriptor new];
 dp.vertexFunction=vf;dp.vertexDescriptor=vd;dp.depthAttachmentPixelFormat=MTLPixelFormatDepth32Float;
 id<MTLRenderPipelineState> depthPS=[gpu newRenderPipelineStateWithDescriptor:dp error:&err];
 if(!depthPS){fprintf(stderr,"DEPTH_PIPELINE_FAIL %s\n",err.localizedDescription.UTF8String);return 7;}
 MTLDepthStencilDescriptor* ds=[MTLDepthStencilDescriptor new];ds.depthCompareFunction=MTLCompareFunctionAlways;ds.depthWriteEnabled=YES;
 id<MTLDepthStencilState> dss=[gpu newDepthStencilStateWithDescriptor:ds];
 MTLTextureDescriptor* depthDesc=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float width:32 height:32 mipmapped:NO];
 depthDesc.storageMode=MTLStorageModePrivate;depthDesc.usage=MTLTextureUsageRenderTarget;
 id<MTLTexture> depth=[gpu newTextureWithDescriptor:depthDesc];
 id<MTLBuffer> depthRead=[gpu newBufferWithLength:256*32 options:MTLResourceStorageModeShared];
 const float paddedVertices[]={99,99,-1,-1,3,-1,-1,3};
 const uint8_t paddedColors[]={0,0,0,0,19,137,231,255,19,137,231,255,19,137,231,255};
 const uint16_t indices[]={65535,0,1,2};
 id<MTLBuffer> pvb=[gpu newBufferWithBytes:paddedVertices length:sizeof(paddedVertices) options:MTLResourceStorageModeShared];
 id<MTLBuffer> pcb=[gpu newBufferWithBytes:paddedColors length:sizeof(paddedColors) options:MTLResourceStorageModeShared];
 id<MTLBuffer> ib=[gpu newBufferWithBytes:indices length:sizeof(indices) options:MTLResourceStorageModeShared];
 id<MTLCommandBuffer> dcmd=[queue commandBuffer];
 MTLRenderPassDescriptor* dpass=[MTLRenderPassDescriptor renderPassDescriptor];
 dpass.depthAttachment.texture=depth;dpass.depthAttachment.clearDepth=1;dpass.depthAttachment.loadAction=MTLLoadActionClear;dpass.depthAttachment.storeAction=MTLStoreActionStore;
 id<MTLRenderCommandEncoder> de=[dcmd renderCommandEncoderWithDescriptor:dpass];[de setRenderPipelineState:depthPS];[de setDepthStencilState:dss];
 [de setVertexBuffer:pvb offset:0 atIndex:30];[de setVertexBuffer:pcb offset:0 atIndex:29];
 IRRuntimeDrawIndexedPrimitives(de,MTLPrimitiveTypeTriangle,3,MTLIndexTypeUInt16,ib,2,1,1,0);[de endEncoding];
 id<MTLBlitCommandEncoder> db=[dcmd blitCommandEncoder];[db copyFromTexture:depth sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0) sourceSize:MTLSizeMake(32,32,1) toBuffer:depthRead destinationOffset:0 destinationBytesPerRow:256 destinationBytesPerImage:8192];[db endEncoding];[dcmd commit];[dcmd waitUntilCompleted];
 if(dcmd.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"DEPTH_GPU_FAIL %s\n",dcmd.error.localizedDescription.UTF8String);return 8;}
 for(unsigned y=0;y<32;y++)for(unsigned x=0;x<32;x++){float v;memcpy(&v,(const uint8_t*)depthRead.contents+y*256+x*4,4);if(v!=0){fprintf(stderr,"DEPTH_PIXEL_FAIL %u %u %g\n",x,y,v);return 9;}}
 printf("NATIVE_INDEXED_DEPTH_FETCH_PASS pixels=1024 baseVertex=1 indexOffset=2 GPU_ms=%g\n",(dcmd.GPUEndTime-dcmd.GPUStartTime)*1000);
 // Procedural vertices and system values must not require a fabricated layout.
 const char* sysvs=R"HLSL(
 struct Out {float4 position:SV_Position;float4 color:COLOR0;};
 [RootSignature("RootFlags(ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT)")]
 Out Main(uint vertex:SV_VertexID,uint instance:SV_InstanceID){
    Out o;float2 p=vertex==0?float2(-1,-1):vertex==1?float2(3,-1):float2(-1,3);
    o.position=float4(p,0,1);o.color=float4(float(instance)/255.0,137.0/255.0,231.0/255.0,1);return o;
 }
 )HLSL";
 id<MTLFunction> sv=[compile(gpu,sysvs,L"vs_6_6",IRShaderStageVertex) newFunctionWithName:@"Main"];
 if(!sv)return 10;
 for(MTLVertexAttribute* a in sv.vertexAttributes)if(a.active){fprintf(stderr,"UNEXPECTED_SYSTEM_ATTRIBUTE %s\n",a.name.UTF8String);return 11;}
 MTLRenderPipelineDescriptor* spd=[MTLRenderPipelineDescriptor new];spd.vertexFunction=sv;spd.fragmentFunction=pf;spd.vertexDescriptor=[MTLVertexDescriptor vertexDescriptor];spd.colorAttachments[0].pixelFormat=MTLPixelFormatRGBA8Unorm;
 id<MTLRenderPipelineState> sysPS=[gpu newRenderPipelineStateWithDescriptor:spd error:&err];
 if(!sysPS){fprintf(stderr,"SYSTEM_PIPELINE_FAIL %s\n",err.localizedDescription.UTF8String);return 12;}
 id<MTLCommandBuffer> scmd=[queue commandBuffer];
 id<MTLRenderCommandEncoder> se=[scmd renderCommandEncoderWithDescriptor:pass];[se setRenderPipelineState:sysPS];
 IRRuntimeDrawPrimitives(se,MTLPrimitiveTypeTriangle,0,3,1,7);[se endEncoding];
 id<MTLBlitCommandEncoder> sb=[scmd blitCommandEncoder];[sb copyFromTexture:tex sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0) sourceSize:MTLSizeMake(32,32,1) toBuffer:read destinationOffset:0 destinationBytesPerRow:256 destinationBytesPerImage:8192];[sb endEncoding];[scmd commit];[scmd waitUntilCompleted];
 if(scmd.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"SYSTEM_GPU_FAIL %s\n",scmd.error.localizedDescription.UTF8String);return 13;}
 // D3D11 IA system values start at zero. StartInstanceLocation is
 // added to the per-instance vertex-buffer fetch, not the logical instance ID.
 // https://learn.microsoft.com/en-us/windows/win32/direct3d11/d3d10-graphics-programming-guide-input-assembler-stage-using
 // https://learn.microsoft.com/en-us/windows/win32/api/d3d11/nf-d3d11-id3d11devicecontext-drawindexedinstanced
 const uint8_t expected[]={0,137,231,255};
 for(unsigned y=0;y<32;y++)for(unsigned x=0;x<32;x++){const uint8_t* v=(const uint8_t*)read.contents+y*256+x*4;if(memcmp(v,expected,4)){fprintf(stderr,"SYSTEM_PIXEL_FAIL %u %u %u %u %u %u\n",x,y,v[0],v[1],v[2],v[3]);return 14;}}
 printf("NATIVE_SYSTEM_VERTEX_FETCH_PASS pixels=1024 baseInstance=7 logicalInstanceID=0 GPU_ms=%g\n",(scmd.GPUEndTime-scmd.GPUStartTime)*1000);
 // Independently verify the base instance really changes native per-instance fetch.
 MTLVertexDescriptor* ivd=[vd copy];ivd.layouts[29].stepFunction=MTLVertexStepFunctionPerInstance;ivd.layouts[29].stepRate=1;
 MTLRenderPipelineDescriptor* ipd=[pd copy];ipd.vertexDescriptor=ivd;
 id<MTLRenderPipelineState> ips=[gpu newRenderPipelineStateWithDescriptor:ipd error:&err];
 if(!ips){fprintf(stderr,"INSTANCE_PIPELINE_FAIL %s\n",err.localizedDescription.UTF8String);return 15;}
 uint8_t instanceColors[8*4]={};memcpy(instanceColors+7*4,colors,4);
 id<MTLBuffer> inst=[gpu newBufferWithBytes:instanceColors length:sizeof(instanceColors) options:MTLResourceStorageModeShared];
 id<MTLCommandBuffer> icmd=[queue commandBuffer];
 id<MTLRenderCommandEncoder> ie=[icmd renderCommandEncoderWithDescriptor:pass];[ie setRenderPipelineState:ips];[ie setVertexBuffer:vb offset:0 atIndex:30];[ie setVertexBuffer:inst offset:0 atIndex:29];
 IRRuntimeDrawPrimitives(ie,MTLPrimitiveTypeTriangle,0,3,1,7);[ie endEncoding];
 id<MTLBlitCommandEncoder> iblit=[icmd blitCommandEncoder];[iblit copyFromTexture:tex sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0) sourceSize:MTLSizeMake(32,32,1) toBuffer:read destinationOffset:0 destinationBytesPerRow:256 destinationBytesPerImage:8192];[iblit endEncoding];[icmd commit];[icmd waitUntilCompleted];
 if(icmd.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"INSTANCE_GPU_FAIL %s\n",icmd.error.localizedDescription.UTF8String);return 16;}
 for(unsigned y=0;y<32;y++)for(unsigned x=0;x<32;x++){const uint8_t* v=(const uint8_t*)read.contents+y*256+x*4;if(memcmp(v,colors,4)){fprintf(stderr,"INSTANCE_PIXEL_FAIL %u %u %u %u %u %u\n",x,y,v[0],v[1],v[2],v[3]);return 17;}}
 printf("NATIVE_INSTANCE_VERTEX_FETCH_PASS pixels=1024 baseInstance=7 GPU_ms=%g\n",(icmd.GPUEndTime-icmd.GPUStartTime)*1000);
 return qualifyExistingWaveHelpers(gpu);
}}
