// SPDX-License-Identifier: GPL-2.0-or-later
// Invoked by test_detroit_packed_storage.py with DETROIT_TEST_VULKAN=1.
// Run with the lavapipe ICD. Binding 0 contains the guest data and binding 1
// captures each lane's result. Compare the whole allocation including guards.
#include <cstdint>
#include <string_view>
#include <vulkan/vulkan.h>
#include <cassert>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <vector>
#define OK(f)                                                                                      \
    do {                                                                                           \
        auto r = (f);                                                                              \
        if (r) {                                                                                   \
            printf("%s failed %d\n", #f, r);                                                       \
            exit(2);                                                                               \
        }                                                                                          \
    } while (0)
int main(int argc, char** argv) {
    VkInstance ins;
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ci.pApplicationInfo = &app;
    OK(vkCreateInstance(&ci, 0, &ins));
    VkPhysicalDevice ph;
    uint32_t n = 1;
    OK(vkEnumeratePhysicalDevices(ins, &n, &ph));
    assert(n);
    VkPhysicalDeviceProperties pr;
    vkGetPhysicalDeviceProperties(ph, &pr);
    puts(pr.deviceName);
    assert(pr.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU);
    assert(pr.apiVersion >= VK_API_VERSION_1_2);
    VkPhysicalDeviceMemoryProperties memory{};
    vkGetPhysicalDeviceMemoryProperties(ph, &memory);
    constexpr auto required =
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    assert((memory.memoryTypes[0].propertyFlags & required) == required);
    float priority = 1;
    VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &priority};
    VkPhysicalDeviceVulkan12Features f12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
    VkPhysicalDeviceVulkan11Features f11{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_FEATURES,
                                         &f12};
    VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &f11};
    vkGetPhysicalDeviceFeatures2(ph, &f);
    assert(f.features.shaderInt16 && f.features.shaderInt64 && f11.storageBuffer16BitAccess);
    assert(f12.storageBuffer8BitAccess && f12.shaderInt8 && f12.shaderBufferInt64Atomics);
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, &f, 0, 1, &qi};
    VkDevice d;
    OK(vkCreateDevice(ph, &di, 0, &d));
    VkQueue q;
    vkGetDeviceQueue(d, 0, 0, &q);
    VkBuffer b;
    VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, 0, 0, 1024,
                          VK_BUFFER_USAGE_STORAGE_BUFFER_BIT};
    OK(vkCreateBuffer(d, &bi, 0, &b));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(d, b, &req);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, req.size, 0};
    VkDeviceMemory mem;
    OK(vkAllocateMemory(d, &ai, 0, &mem));
    OK(vkBindBufferMemory(d, b, mem, 0));
    void* mapped;
    OK(vkMapMemory(d, mem, 0, 1024, 0, &mapped));
    VkDescriptorSetLayoutBinding bind[2] = {
        {0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT},
        {1, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT}};
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, 0, 0, 2,
                                       bind};
    VkDescriptorSetLayout l;
    OK(vkCreateDescriptorSetLayout(d, &li, 0, &l));
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 1, &l};
    VkPipelineLayout layout;
    OK(vkCreatePipelineLayout(d, &pi, 0, &layout));
    VkDescriptorPoolSize ps{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 2};
    VkDescriptorPoolCreateInfo dp{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, 0, 0, 1, 1, &ps};
    VkDescriptorPool pool;
    OK(vkCreateDescriptorPool(d, &dp, 0, &pool));
    VkDescriptorSetAllocateInfo sa{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, 0, pool, 1, &l};
    VkDescriptorSet set;
    OK(vkAllocateDescriptorSets(d, &sa, &set));
    VkDescriptorBufferInfo buffers[2] = {{b, 0, 512}, {b, 512, 512}};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, set,    0, 0, 2,
                           VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,      0, buffers};
    vkUpdateDescriptorSets(d, 1, &w, 0, 0);
    VkCommandPoolCreateInfo cp{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    VkCommandPool cmd;
    OK(vkCreateCommandPool(d, &cp, 0, &cmd));
    for (int a = 1; a < argc; a++) {
        int bits = 64, mode = 0, write = 0;
        const std::string_view name{argv[a]};
        if (name != "spill.spv" && name != "guest.spv") {
            const int fields = sscanf(argv[a], "%d-%d-%d", &bits, &mode, &write);
            assert(fields == 3 && (bits == 8 || bits == 16));
        }
        std::ifstream file(argv[a], std::ios::binary | std::ios::ate);
        assert(file);
        size_t len = file.tellg();
        assert(len && len % 4 == 0);
        file.seekg(0);
        std::vector<uint32_t> words(len / 4);
        file.read((char*)words.data(), len);
        VkShaderModuleCreateInfo si{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, len,
                                    words.data()};
        VkShaderModule mod;
        OK(vkCreateShaderModule(d, &si, 0, &mod));
        VkComputePipelineCreateInfo cpi{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
                                        0,
                                        0,
                                        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0,
                                         VK_SHADER_STAGE_COMPUTE_BIT, mod, "main"},
                                        layout};
        VkPipeline pipe;
        OK(vkCreateComputePipelines(d, 0, 1, &cpi, 0, &pipe));
        VkCommandBufferAllocateInfo cb{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, cmd,
                                       VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
        VkCommandBuffer c;
        OK(vkAllocateCommandBuffers(d, &cb, &c));
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        OK(vkBeginCommandBuffer(c, &begin));
        vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
        vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &set, 0, 0);
        vkCmdDispatch(c, 1, 1, 1);
        VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr,
                                VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_HOST_READ_BIT};
        vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0,
                             1, &barrier, 0, nullptr, 0, nullptr);
        OK(vkEndCommandBuffer(c));
        VkSubmitInfo sub{VK_STRUCTURE_TYPE_SUBMIT_INFO, 0, 0, 0, 0, 1, &c};
        for (int j = 0; j < 16; j++) {
            unsigned char expected[1024];
            for (int i = 0; i < 1024; i++)
                expected[i] = i * 13 + j * 31;
            constexpr uint64_t x = 0x100000001ull;
            // Force both successful and failed compare-exchange paths.
            if (bits == 64 && j == 0)
                memcpy(expected + 56, &x, 8);
            memcpy(mapped, expected, 1024);
            if (bits == 64) {
                uint64_t v;
                memcpy(&v, expected + 56, 8);
                v = (((v - x) & ~uint64_t{1}) | 0x400000000ull) ^ 0x800000003ull;
                if (v == 0xc00000003ull)
                    v = x;
                memcpy(expected + 56, &v, 8);
            } else
                for (int i = 0; i < 64; i++) {
                    int off = (i + 1) * (bits / 8);
                    uint32_t val = 0xdead80a0u + i;
                    if (write)
                        memcpy(expected + off, &val, bits / 8);
                    val = 0;
                    memcpy(&val, expected + off, bits / 8);
                    if (write && bits == 16)
                        val = (int16_t)val;
                    memcpy(expected + 512 + i * 4, &val, 4);
                }
            OK(vkQueueSubmit(q, 1, &sub, 0));
            OK(vkQueueWaitIdle(q));
            for (int i = 0; i < 1024; i++)
                if (expected[i] != ((unsigned char*)mapped)[i]) {
                    printf("%s byte %d actual %x expected %x\n", argv[a], i,
                           ((unsigned char*)mapped)[i], expected[i]);
                    return 1;
                }
        }
        printf("PASS %s x16\n", argv[a]);
        vkDestroyPipeline(d, pipe, 0);
        vkDestroyShaderModule(d, mod, 0);
    }
    vkDestroyCommandPool(d, cmd, 0);
    vkDestroyDescriptorPool(d, pool, 0);
    vkDestroyPipelineLayout(d, layout, 0);
    vkDestroyDescriptorSetLayout(d, l, 0);
    vkUnmapMemory(d, mem);
    vkDestroyBuffer(d, b, 0);
    vkFreeMemory(d, mem, 0);
    vkDestroyDevice(d, 0);
    vkDestroyInstance(ins, 0);
}
