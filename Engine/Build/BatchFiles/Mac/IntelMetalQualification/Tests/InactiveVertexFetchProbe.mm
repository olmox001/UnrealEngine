#import <Metal/Metal.h>
#import <Foundation/Foundation.h>
#include "dxcapi.h"
#include "metal_irconverter.h"
#define IR_PRIVATE_IMPLEMENTATION
#include "metal_irconverter_runtime.h"
#include <vector>
#include <cstdio>
#include <cstring>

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

int main(int argc,char** argv){@autoreleasepool{
 id<MTLDevice> gpu=nil;for(id<MTLDevice> d in MTLCopyAllDevices())if([d.name containsString:@"Radeon"])gpu=d;if(!gpu)return 1;
 const char* vs=R"HLSL(
 [RootSignature("RootFlags(ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT)")]
 float4 Main(float4 unused:ATTRIBUTE0,uint v:SV_VertexID):SV_Position {
 float2 p=v==0?float2(-1,-1):v==1?float2(3,-1):float2(-1,3);
 return float4(p,0.5,1);}
 )HLSL";
 id<MTLFunction> vf=[compile(gpu,vs,L"vs_6_6",IRShaderStageVertex) newFunctionWithName:@"Main"];if(!vf)return 2;
 bool fill=!(argc>1 && strcmp(argv[1],"unmapped")==0); bool inactive=false;
 MTLVertexDescriptor* vd=[MTLVertexDescriptor vertexDescriptor];
 for(MTLVertexAttribute* a in vf.vertexAttributes){
  printf("ATTRIBUTE %s index=%lu active=%d type=%lu\n",a.name.UTF8String,(unsigned long)a.attributeIndex,a.active,(unsigned long)a.attributeType);
  inactive|=!a.active;
  if(fill||a.active){vd.attributes[a.attributeIndex].format=MTLVertexFormatFloat4;vd.attributes[a.attributeIndex].bufferIndex=30;vd.layouts[30].stride=16;}
 }
 if(!inactive){fprintf(stderr,"NO_INACTIVE_ATTRIBUTE\n");return 3;}
 MTLRenderPipelineDescriptor* pd=[MTLRenderPipelineDescriptor new];
 pd.vertexFunction=vf;pd.vertexDescriptor=vd;pd.depthAttachmentPixelFormat=MTLPixelFormatDepth24Unorm_Stencil8;pd.stencilAttachmentPixelFormat=MTLPixelFormatDepth24Unorm_Stencil8;
 pd.colorAttachments[0].pixelFormat=MTLPixelFormatBGRA8Unorm;pd.colorAttachments[0].writeMask=MTLColorWriteMaskNone;pd.colorAttachments[0].blendingEnabled=YES;
 pd.inputPrimitiveTopology=MTLPrimitiveTopologyClassTriangle;
 printf("CONFIG inactiveLayout=%d D24=%d\n",fill,gpu.depth24Stencil8PixelFormatSupported);fflush(stdout);
 NSError* err=nil;id<MTLRenderPipelineState> ps=[gpu newRenderPipelineStateWithDescriptor:pd error:&err];
 if(!ps){fprintf(stderr,"INACTIVE_PSO_FAIL %s\n",err.localizedDescription.UTF8String);return 4;}
 printf("INACTIVE_PSO_PASS\n");
 MTLTextureDescriptor* td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth24Unorm_Stencil8 width:32 height:32 mipmapped:NO];td.storageMode=MTLStorageModePrivate;td.usage=MTLTextureUsageRenderTarget;id<MTLTexture> depth=[gpu newTextureWithDescriptor:td];
 MTLTextureDescriptor* cd=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:32 height:32 mipmapped:NO];cd.storageMode=MTLStorageModePrivate;cd.usage=MTLTextureUsageRenderTarget;id<MTLTexture> color=[gpu newTextureWithDescriptor:cd];
 MTLDepthStencilDescriptor* ds=[MTLDepthStencilDescriptor new];ds.depthCompareFunction=MTLCompareFunctionAlways;ds.depthWriteEnabled=YES;
 id<MTLDepthStencilState> dss=[gpu newDepthStencilStateWithDescriptor:ds];
 float v[12]={0};id<MTLBuffer> vb=[gpu newBufferWithBytes:v length:sizeof(v) options:MTLResourceStorageModeShared];
 id<MTLCommandQueue> q=[gpu newCommandQueue];id<MTLCommandBuffer> cmd=[q commandBuffer];
 MTLRenderPassDescriptor* pass=[MTLRenderPassDescriptor renderPassDescriptor];pass.depthAttachment.texture=depth;pass.depthAttachment.clearDepth=1;pass.depthAttachment.loadAction=MTLLoadActionClear;pass.depthAttachment.storeAction=MTLStoreActionStore;pass.stencilAttachment.texture=depth;pass.stencilAttachment.loadAction=MTLLoadActionClear;pass.stencilAttachment.storeAction=MTLStoreActionStore;pass.colorAttachments[0].texture=color;pass.colorAttachments[0].loadAction=MTLLoadActionClear;pass.colorAttachments[0].storeAction=MTLStoreActionStore;
 id<MTLRenderCommandEncoder> enc=[cmd renderCommandEncoderWithDescriptor:pass];[enc setRenderPipelineState:ps];[enc setDepthStencilState:dss];if(fill)[enc setVertexBuffer:vb offset:0 atIndex:30];IRRuntimeDrawPrimitives(enc,MTLPrimitiveTypeTriangle,0,3,1,0);[enc endEncoding];[cmd commit];[cmd waitUntilCompleted];
 if(cmd.status!=MTLCommandBufferStatusCompleted){fprintf(stderr,"INACTIVE_DRAW_FAIL %s\n",cmd.error.localizedDescription.UTF8String);return 5;}
 printf("INACTIVE_DRAW_PASS\n");return 0;
}}
