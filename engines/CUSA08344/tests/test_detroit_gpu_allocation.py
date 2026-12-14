# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the real bounded retry policy with simulated Vulkan allocation results."""
from pathlib import Path
import os, subprocess, tempfile
engine=Path(__file__).resolve().parents[1]
gpu=engine/'gpu/shadps4'
base=gpu/'video_core'
header=base/'renderer_vulkan/vk_allocation_retry.h'
image=(base/'texture_cache/image.cpp').read_text()
buffer=(base/'buffer_cache/buffer.cpp').read_text()
assert 'if (Vulkan::IsRecoverableAllocationError(result))' in image
assert 'result = Vulkan::RetryAllocationWithRoom(result,' in buffer
assert buffer.index('retry_ci.flags &= ~VMA_ALLOCATION_CREATE_WITHIN_BUDGET_BIT;') < buffer.index('result = Vulkan::RetryAllocationWithRoom(result,')
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);(p/'vulkan').mkdir()
    (p/'vulkan/vulkan.h').write_text('''#pragma once
enum VkResult { VK_SUCCESS=0, VK_ERROR_OUT_OF_HOST_MEMORY=-1,
VK_ERROR_OUT_OF_DEVICE_MEMORY=-2, VK_ERROR_DEVICE_LOST=-4, VK_ERROR_FORMAT_NOT_SUPPORTED=-11 };
''')
    c=p/'test.cpp'
    c.write_text(r'''
#include "video_core/renderer_vulkan/vk_allocation_retry.h"
#include <cassert>
using namespace Vulkan;
int main() {
    int rooms=0, allocs=0;
    auto room=[&](int attempt){assert(attempt==rooms++);return true;};
    auto success=[&](){++allocs;return VK_SUCCESS;};
    assert(IsRecoverableAllocationError(VK_ERROR_OUT_OF_HOST_MEMORY));
    assert(IsRecoverableAllocationError(VK_ERROR_OUT_OF_DEVICE_MEMORY));
    assert(!IsRecoverableAllocationError(VK_ERROR_DEVICE_LOST));
    assert(!IsRecoverableAllocationError(VK_ERROR_FORMAT_NOT_SUPPORTED));
    assert(RetryAllocationWithRoom(VK_ERROR_OUT_OF_HOST_MEMORY,room,success)==VK_SUCCESS);
    assert(rooms==1&&allocs==1);
    rooms=allocs=0;
    auto mixed=[&](){return ++allocs==1?VK_ERROR_OUT_OF_HOST_MEMORY:VK_SUCCESS;};
    assert(RetryAllocationWithRoom(VK_ERROR_OUT_OF_DEVICE_MEMORY,room,mixed)==VK_SUCCESS);
    assert(rooms==2&&allocs==2);
    rooms=allocs=0;
    auto oom=[&](){++allocs;return VK_ERROR_OUT_OF_HOST_MEMORY;};
    assert(RetryAllocationWithRoom(VK_ERROR_OUT_OF_HOST_MEMORY,room,oom)==VK_ERROR_OUT_OF_HOST_MEMORY);
    assert(rooms==3&&allocs==3);
    rooms=allocs=0;
    auto lost=[&](){++allocs;return VK_ERROR_DEVICE_LOST;};
    assert(RetryAllocationWithRoom(VK_ERROR_OUT_OF_HOST_MEMORY,room,lost)==VK_ERROR_DEVICE_LOST);
    assert(rooms==1&&allocs==1);
    rooms=allocs=0;
    assert(RetryAllocationWithRoom(VK_ERROR_DEVICE_LOST,room,success)==VK_ERROR_DEVICE_LOST);
    assert(RetryAllocationWithRoom(VK_SUCCESS,room,success)==VK_SUCCESS);
    assert(!rooms&&!allocs);
    auto no_room=[&](int attempt){assert(attempt==0);++rooms;return false;};
    assert(RetryAllocationWithRoom(VK_ERROR_OUT_OF_HOST_MEMORY,no_room,success)==VK_ERROR_OUT_OF_HOST_MEMORY);
    assert(rooms==1&&!allocs);
}
''')
    exe=p/'test'
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I',str(p),'-I',str(gpu),str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('PASS: host/device OOM recovery, mixed errors, retry cap, no room and device loss')
