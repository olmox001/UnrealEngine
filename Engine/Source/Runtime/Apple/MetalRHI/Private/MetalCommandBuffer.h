// Copyright Epic Games, Inc. All Rights Reserved.
// Use of this file is governed by the Unreal Engine End User License Agreement in LICENSE.txt (https://www.unrealengine.com/eula), unless a custom license from Epic governs your use.

#pragma once

#include "MetalThirdParty.h"
#include "MetalResources.h"
#include "MetalShaderResources.h"
#include "RHIBreadcrumbs.h"
#include "MetalProfiler.h"
#include "MetalCommandQueue.h"
#if PLATFORM_MAC_X86
#include "HAL/CriticalSection.h"
#include "Misc/ScopeLock.h"
#endif

class FMetalCommandBuffer
{
public:
    FMetalCommandBuffer(MTL::CommandBuffer* InCommandBuffer, FMetalCommandQueue& Queue) 
	: EventStream(Queue.GetProfilerQueue())
    {
        CommandBuffer = InCommandBuffer;
		CommandBuffer->retain();
    }
	
	~FMetalCommandBuffer()
	{
		CommandBuffer->release();
#if PLATFORM_MAC_X86
        for (NS::Object* Object : HeldResidencyObjects)
        {
            Object->release();
        }
#endif
	}
    
    FORCEINLINE MTL::CommandBuffer*& GetMTLCmdBuffer() { return CommandBuffer; }

#if PLATFORM_MAC_X86
    // Command buffers may use unretained references. Hold bindless residency
    // objects explicitly until this work buffer is retired by MetalSubmission.
    void HoldResidencyObject(NS::Object* Object)
    {
        FScopeLock Lock(&ResidencyObjectsCS);
        HoldResidencyObjectLocked(Object);
    }

    template<typename TObject>
    void HoldResidencyObjects(const TArray<TObject*>& Objects)
    {
        FScopeLock Lock(&ResidencyObjectsCS);
        for (TObject* Object : Objects)
        {
            HoldResidencyObjectLocked(Object);
        }
    }

private:
    void HoldResidencyObjectLocked(NS::Object* Object)
    {
        check(Object);
        bool bAlreadyHeld = false;
        HeldResidencyObjects.Add(Object, &bAlreadyHeld);
        if (!bAlreadyHeld)
        {
            Object->retain();
        }
    }

public:
#endif
	
#if WITH_RHI_BREADCRUMBS
	void BeginBreadcrumb(FMetalBreadcrumbInstance* Instance)
	{
		FMetalBreadcrumbTrackerObject TrackerObject;
		TrackerObject.Type = EMetalBreadcrumbTrackerType::Begin;
		TrackerObject.CmdBuffer = this;
		TrackerObject.Instance = Instance;
		BreadcrumbTrackerStream.Add(TrackerObject);
	}

	void EndBreadcrumb(FMetalBreadcrumbInstance* Instance)
	{
		FMetalBreadcrumbTrackerObject TrackerObject;
		TrackerObject.Type = EMetalBreadcrumbTrackerType::End;
		TrackerObject.CmdBuffer = this;
		TrackerObject.Instance = Instance;
		BreadcrumbTrackerStream.Add(TrackerObject);
	}
#endif
    
	void AddCounterSample(FMetalCounterSamplePtr CounterSample)
	{
		if(!CounterSample)
		{
			return;
		}
		
	#if WITH_RHI_BREADCRUMBS
		FMetalBreadcrumbTrackerObject TrackerObject;
		TrackerObject.Type = EMetalBreadcrumbTrackerType::Encode;
		TrackerObject.CmdBuffer = this;
		TrackerObject.CounterSample = CounterSample;
		BreadcrumbTrackerStream.Add(TrackerObject);
	#endif
		
		CounterSamples.Add(CounterSample);
	}
	
	void SetBeginWorkTimestamp(uint64_t* Timestamp)
	{
		BeginWorkTimestamp = Timestamp;
	}
	
	void SetEndWorkTimestamp(uint64_t* Timestamp)
	{
		EndWorkTimestamp = Timestamp;
	}

	template <typename TEventType, typename... TArgs>
	TEventType& EmplaceProfilerEvent(TArgs&&... Args)
	{
		TEventType& Data = EventStream.Emplace<TEventType>(Forward<TArgs>(Args)...);

		if constexpr (std::is_same_v<UE::RHI::GPUProfiler::FEvent::FBeginWork, TEventType>)
		{
			// Store BeginEvents in a separate array as the CPUTimestamp field needs updating at submit time.
			BeginEvents.Add(&Data);
		}
		
		// Not sure what to do here, ask Luke!
		return Data;
	}
	
	void FlushProfilerEvents(UE::RHI::GPUProfiler::FEventStream& Destination, uint64 CPUTimestamp)
	{
		for (UE::RHI::GPUProfiler::FEvent::FBeginWork* BeginEvent : BeginEvents)
		{
			BeginEvent->CPUTimestamp = CPUTimestamp;
		}
		BeginEvents.Reset();
		Destination.Append(MoveTemp(EventStream));
	}
	
	TArray<FMetalRHIRenderQuery*> TimestampQueries;
	TArray<FMetalRHIRenderQuery*> OcclusionQueries;
	TArray<FMetalCounterSamplePtr> CounterSamples;

	UE::RHI::GPUProfiler::FEventStream EventStream;
	TArray<UE::RHI::GPUProfiler::FEvent::FBeginWork*, TInlineAllocator<8>> BeginEvents;
	
#if WITH_RHI_BREADCRUMBS
	TArray<FMetalBreadcrumbTrackerObject> BreadcrumbTrackerStream;
#endif
	
	uint64_t* BeginWorkTimestamp;
	uint64_t* EndWorkTimestamp;
	
private:
    MTL::CommandBuffer* CommandBuffer;
#if PLATFORM_MAC_X86
    FCriticalSection ResidencyObjectsCS;
    TSet<NS::Object*> HeldResidencyObjects;
#endif
};
