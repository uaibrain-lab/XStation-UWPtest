// SPDX-FileCopyrightText: Copyright 2025-2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>

#include "common/serdes.h"
#include "core/emulator_settings.h"
#include "shader_recompiler/frontend/fetch_shader.h"
#include "shader_recompiler/info.h"
#include "video_core/cache_storage.h"
#include "video_core/renderer_vulkan/vk_instance.h"
#include "video_core/renderer_vulkan/vk_pipeline_cache.h"
#include "video_core/renderer_vulkan/vk_shader_util.h"

namespace Serialization {
/* You should increment versions below once corresponding serialization scheme is changed. */
// bbport: above every version a release has used (1.9.2: 11, 8, 6), never back to an old one: the
// GPU rollback to 1.8.2's code took them back to 7, 7, 5, and a cache another build wrote into
// the same folder then passed as this build's.
static constexpr u32 ShaderBinaryVersion = 81u; // 81: 64-bit S_MEMTIME fallback constant, Flat on lane inputs in fragment shaders only; 80: DS_MIN/MAX[_RTN]_F32 via paired integer atomics; 79: SDWA VOPC SGPR destination, F32x2 SSA undef, CFG fallthrough; 78: upstream recompiler backports (EXEC scope, phi order/folding, undef U64, RCP/RSQ clamp, coarse derivatives, EmitCut); 77: upstream opcode backports (S_BFM_B64, S_GETREG_B32, S_SLEEP, BUFFER_WBINVL1(_SC), IMAGE_SAMPLE_D_CL, IMAGE_GATHER4_C_L); 76: 64-bit buffer atomics X2 (add/sub/and/or/xor/cmpswap), GLC return and 32-bit BUFFER_ATOMIC_SUB; 75: mixed unobserved additive LDS64 reductions; 74: merge DET-009 element-index correction and Work shader changes; 73: DS subword and integer reductions; 72: sub-dword descriptor offsets; 71: typed LDS/GDS storage and spill barriers; 70: packed storage access; 69: preserve independent LDS halfword updates; 68: reuse existing LDS control barriers; 67: LDS read-modify-write atomic hazards; 66: subgroup clock divergence; 65: retain arithmetic wave64 lowerings when LDS budget is exhausted; 64: split-word inverse ballot mask provenance; 63: native ReadLane uses subgroup shuffle; 62: LDS barrier guards for partial returns; 61: suppress wave64 LDS collectives after partial returns; 60: avoid LDS scratch for arithmetic-only wave64 lowering; 59: complete inverse ballot mask producer traversal; 58: LDS barrier after final shared access; 57: LDS divergent conditional loop exits; 56: atomic and WriteLane divergence guards; 55: subgroup-dependent barrier guards; 54: conservative phi control divergence; 53: dynamic ReadLane in uniform emulated wave64 blocks; 52: dynamic lane alias and phi producer guards; 51: workgroup divergence guards and explicit opt-in tail barriers; 50: typed image atomic pointers and single-CAS float atomics; 49: bounded image atomics and single-CAS buffer float min/max; 48: integer gather via four addressed texel reads; 47: multidimensional integer fetch; 46: integer texture border colors; 45: integer texture LOD selection from derivatives; 44: integer fetch sampler addressing; 43: bounded integer texture fetch and signed offsets; 42: depth-reference gradient sampling and image atomic subtraction; 41: depth comparison sample variants and array layer coordinate fix; 40: integer multiply-accumulate, carry outputs and bitfield bounds; 39: divide result fixup and packed byte/word operations; 38: IEEE classification and saturated scalar conversions; 37: vector half precision, packed signed math and shift fixes; 36: complete vector comparisons and FP64 conversions; 35: scalar bitwise, conditional move, bit scan and sign extension; 34: complete SAVEEXEC and scalar shift operations; 33: correct 64-bit first-set-bit scans; 32: race-free wave64 scratch and partial wave bounds; 31: always lower WriteLane; 30: preserve both EXEC halves on scalar writes; partial constant inverse ballots (Detroit Gallery); 29: plain-loop cs 1bdc8340, 4d052300 (Detroit); 28: integer texture samples as texel reads (Detroit); 27: for all shaders; 26: windows over waterfall indices instead of DMA (Detroit); 25: plain-loop cs f6fc43e1, 64dc5df7 (Detroit); 24: WaveMaxU32 (Detroit); 23: material pointers at x, x + 1 too (Detroit); 22: ReadFirstLane(user data + instance) offsets (Detroit); 21: walker follows material pointers loaded from buffers (Detroit, 2026-11-08); 20: SRT walker gets the workgroup id, split dispatches (Detroit, 2026-11-08); 19: mrt_mask only for real exports (Detroit); 18: per-shader loop guard (Detroit, 2026-11-08); 17: helper-lane ReadFirstLane + wave64 half base (Spider-Man, 2026-11-05); 13: SRT windows over workgroup ids, 15: per-shader DMA, 16: value-indexed windows (God of War, 2026-11-04; 14 was an Xbox test build)
static constexpr u32 ShaderMetaVersion = 20u; // 20: integer sampler Z address specialization; 19: integer sampler border color specialization; 18: sampler LOD specialization; 17: integer fetch sampler axis specialization; 16: invalidate potentially patched SRT walkers; 15: is_srgb only with a degamma sampler, integer_fetch_* only for the texel-read programs (Detroit, 2026-11-10); 14: PersistentSrtInfo draw_value_out/in (Detroit, 2026-11-08); 13: PersistentSrtInfo::workgroup_dependent (Detroit, 2026-11-08); 12: mrt_mask only for real exports (Detroit, 2026-11-08); 10: permutation indices never reused (bbport)
                                               // 11: Info::loads saved (bbport)
static constexpr u32 PipelineKeyVersion = 11u; // 8: + geometry, 9: baked state, 10: baked off by default (bbport, Dozen)

// bbport: shader binaries carry no version of their own, so their names do: a build with another
// version writes its binaries beside these instead of over them (where a shader's metadata
// passed its version check and then loaded the other build's binary).
static std::string ShaderBinaryName(u64 pgm_hash, size_t perm_idx) {
    return fmt::format("{:#018x}_{}_v{}", pgm_hash, perm_idx, ShaderBinaryVersion);
}
} // namespace Serialization

namespace Vulkan {

void RegisterPipelineData(const ComputePipelineKey& key,
                          ComputePipeline::SerializationSupport& sdata) {
    if (!Storage::DataBase::Instance().IsOpened()) {
        return;
    }

    Serialization::Archive ar{};
    Serialization::Writer pldata{ar};

    pldata.Write(Serialization::PipelineKeyVersion);
    pldata.Write(u32{1}); // compute

    key.Serialize(ar);
    sdata.Serialize(ar);

    Storage::DataBase::Instance().Save(Storage::BlobType::PipelineKey,
                                       fmt::format("c_{:#018x}", key.value), ar.TakeOff());
}

void RegisterPipelineData(const GraphicsPipelineKey& key, u64 hash,
                          GraphicsPipeline::SerializationSupport& sdata) {
    if (!Storage::DataBase::Instance().IsOpened()) {
        return;
    }

    Serialization::Archive ar{};
    Serialization::Writer pldata{ar};

    pldata.Write(Serialization::PipelineKeyVersion);
    pldata.Write(u32{0}); // graphics

    key.Serialize(ar);
    sdata.Serialize(ar);

    Storage::DataBase::Instance().Save(Storage::BlobType::PipelineKey,
                                       fmt::format("g_{:#018x}", hash), ar.TakeOff());
}

void RegisterShaderMeta(const Shader::Info& info,
                        const std::optional<Shader::Gcn::FetchShaderData>& fetch_shader_data,
                        const Shader::StageSpecialization& spec, size_t perm_hash,
                        size_t perm_idx) {
    if (!Storage::DataBase::Instance().IsOpened()) {
        return;
    }

    Serialization::Archive ar;
    Serialization::Writer meta{ar};

    meta.Write(Serialization::ShaderMetaVersion);
    meta.Write(Serialization::ShaderBinaryVersion);

    meta.Write(perm_hash);
    meta.Write(perm_idx);

    spec.Serialize(ar);
    info.Serialize(ar);

    Storage::DataBase::Instance().Save(Storage::BlobType::ShaderMeta,
                                       fmt::format("{:#018x}", perm_hash), ar.TakeOff());
}

void RegisterShaderBinary(std::vector<u32>&& spv, u64 pgm_hash, size_t perm_idx) {
    if (!Storage::DataBase::Instance().IsOpened()) {
        return;
    }

    Storage::DataBase::Instance().Save(Storage::BlobType::ShaderBinary,
                                       Serialization::ShaderBinaryName(pgm_hash, perm_idx),
                                       std::move(spv));
}

bool LoadShaderMeta(Serialization::Archive& ar, Shader::Info& info,
                    std::optional<Shader::Gcn::FetchShaderData>& fetch_shader_data,
                    Shader::StageSpecialization& spec, size_t& perm_idx) {
    Serialization::Reader meta{ar};

    u32 meta_version{};
    meta.Read(meta_version);
    if (meta_version != Serialization::ShaderMetaVersion) {
        return false;
    }

    u32 binary_version{};
    meta.Read(binary_version);
    if (binary_version != Serialization::ShaderBinaryVersion) {
        return false;
    }

    u64 perm_hash_ar{};
    meta.Read(perm_hash_ar);
    meta.Read(perm_idx);

    spec.Deserialize(ar);
    info.Deserialize(ar);

    // Motion vertex shaders embed session-local buffer device addresses. They must be
    // recompiled for the current allocation, never loaded from a previous process.
    if (info.hw_stage == Shader::HwStage::Vertex && spec.runtime_info.hw.vs.motion_vectors) {
        return false;
    }

    fetch_shader_data = spec.fetch_shader_data;
    return true;
}

void ComputePipelineKey::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer key{ar};
    key.Write(value);
}

bool ComputePipelineKey::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader key{ar};
    key.Read(value);
    return true;
}

void ComputePipeline::SerializationSupport::Serialize(Serialization::Archive& ar) const {
    // Nothing here yet
    return;
}

bool ComputePipeline::SerializationSupport::Deserialize(Serialization::Archive& ar) {
    // Nothing here yet
    return true;
}

struct PipelineCache::PreloadJob {
    bool compute{};
    ComputePipelineKey compute_key{};
    GraphicsPipelineKey graphics_key{};
    std::array<const Shader::Info*, MaxShaderStages> infos{};
    std::array<Shader::RuntimeInfo, MaxShaderStages> runtime_infos{};
    std::array<vk::ShaderModule, MaxShaderStages> modules{};
    std::optional<Shader::Gcn::FetchShaderData> fetch_shader{};
    GraphicsPipeline::SerializationSupport graphics_sdata{};
    ComputePipeline::SerializationSupport compute_sdata{};
    std::unique_ptr<GraphicsPipeline> graphics;
    std::unique_ptr<ComputePipeline> compute_pipeline;
};

bool PipelineCache::LoadComputePipeline(Serialization::Archive& ar) {
    compute_key.Deserialize(ar);

    ComputePipeline::SerializationSupport sdata{};
    sdata.Deserialize(ar);

    std::vector<u8> meta_blob;
    Storage::DataBase::Instance().Load(Storage::BlobType::ShaderMeta,
                                       fmt::format("{:#018x}", compute_key.value), meta_blob);
    if (meta_blob.empty()) {
        return false;
    }

    Serialization::Archive meta_ar{std::move(meta_blob)};

    if (!LoadPipelineStage(meta_ar, 0)) {
        return false;
    }

    const auto [it, is_new] = compute_pipelines.try_emplace(compute_key);
    ASSERT(is_new);

    if (preload_jobs) {
        auto& job = preload_jobs->emplace_back();
        job.compute = true;
        job.compute_key = compute_key;
        job.infos = sel.infos;
        job.modules = sel.modules;
        sel.infos.fill(nullptr);
        sel.modules.fill(nullptr);
        return true;
    }

    it.value() =
        std::make_unique<ComputePipeline>(instance, scheduler, desc_heap, profile, *pipeline_cache,
                                          compute_key, *sel.infos[0], sel.modules[0], sdata, true);

    sel.infos.fill(nullptr);
    sel.modules.fill(nullptr);

    // bbport: a cached pipeline the driver cannot create (a new driver, or one saved by a build
    // that stopped on it) stopped every start here. It is compiled again when the game uses it.
    if (!it.value()->IsValid()) {
        compute_pipelines.erase(compute_key);
        return false;
    }
    return true;
}

void GraphicsPipelineKey::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer key{ar};

    key.Write(this, sizeof(*this));
}

bool GraphicsPipelineKey::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader key{ar};

    key.Read(this, sizeof(*this));
    return true;
}

void GraphicsPipeline::SerializationSupport::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer sdata{ar};

    sdata.Write(&vertex_attributes, sizeof(vertex_attributes));
    sdata.Write(&vertex_bindings, sizeof(vertex_bindings));
    sdata.Write(&divisors, sizeof(divisors));
    sdata.Write(multisampling);
    sdata.Write(tcs);
    sdata.Write(tes);
    // bbport (Dozen): the rect/quad-list geometry shader. Rebuilt while preloading it lacked the
    // guest's interpolator setup and forwarded no attributes (flat full-screen passes).
    sdata.Write(geometry);
}

bool GraphicsPipeline::SerializationSupport::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader sdata{ar};

    sdata.Read(&vertex_attributes, sizeof(vertex_attributes));
    sdata.Read(&vertex_bindings, sizeof(vertex_bindings));
    sdata.Read(&divisors, sizeof(divisors));
    sdata.Read(multisampling);
    sdata.Read(tcs);
    sdata.Read(tes);
    sdata.Read(geometry);
    return true;
}

bool PipelineCache::LoadGraphicsPipeline(Serialization::Archive& ar) {
    // bbport: a pipeline that failed to load (a stale stage) returned with the stages it had
    // already loaded still selected, and the next one kept them for the stages it does not have:
    // a shadow pipeline (no fragment shader) was built with another pipeline's fragment shader,
    // and cast striped shadows (Chalice Dungeons, NVIDIA, a cache with stale entries).
    sel.infos.fill(nullptr);
    sel.modules.fill(nullptr);
    sel.fetch_shader.reset();
    sel.graphics_key.Deserialize(ar);

    // bbport: motion-vector pipelines are never preloaded. Their vertex shader embeds session-
    // local buffer addresses (see LoadShaderMeta), and the shader metadata is stored once per
    // program, not per permutation: the meta found for a motion pipeline's stages could be the
    // plain permutation, so LoadShaderMeta's motion check missed it and the preload built the
    // 8-attachment motion key with plain shaders. The AMD driver refused some of these
    // (ErrorUnknown: the startup crash), and the ones it accepted were registered under the
    // motion key without motion output. Built at first use instead, like the vertex shaders.
    if (sel.graphics_key.motion_vectors) {
        return false;
    }

    GraphicsPipeline::SerializationSupport sdata{};
    sdata.Deserialize(ar);

    for (int stage_idx = 0; stage_idx < MaxShaderStages; ++stage_idx) {
        const auto& hash = sel.graphics_key.stage_hashes[stage_idx];
        if (!hash) {
            continue;
        }

        std::vector<u8> meta_blob;
        Storage::DataBase::Instance().Load(Storage::BlobType::ShaderMeta,
                                           fmt::format("{:#018x}", hash), meta_blob);
        if (meta_blob.empty()) {
            return false;
        }

        Serialization::Archive meta_ar{std::move(meta_blob)};

        if (!LoadPipelineStage(meta_ar, stage_idx)) {
            return false;
        }
    }

    const auto [it, is_new] = graphics_pipelines.try_emplace(sel.graphics_key);
    ASSERT(is_new);

    if (preload_jobs) {
        auto& job = preload_jobs->emplace_back();
        job.graphics_key = sel.graphics_key;
        job.infos = sel.infos;
        job.runtime_infos = sel.runtime_infos;
        job.modules = sel.modules;
        job.fetch_shader = sel.fetch_shader;
        job.graphics_sdata = sdata;
        sel.infos.fill(nullptr);
        sel.modules.fill(nullptr);
        sel.fetch_shader.reset();
        return true;
    }

    it.value() = std::make_unique<GraphicsPipeline>(
        instance, scheduler, desc_heap, profile, sel.graphics_key, *pipeline_cache, sel.infos,
        sel.runtime_infos, sel.fetch_shader, sel.modules, sdata, true);

    sel.infos.fill(nullptr);
    sel.modules.fill(nullptr);
    sel.fetch_shader.reset();

    // bbport: as for compute pipelines, a failed one is left to compile when the game uses it.
    if (!it.value()->IsValid()) {
        graphics_pipelines.erase(sel.graphics_key);
        return false;
    }
    return true;
}

bool PipelineCache::LoadPipelineStage(Serialization::Archive& ar, size_t stage) {
    auto program = std::make_unique<Program>();
    Shader::StageSpecialization spec{};
    spec.info = &program->info;
    size_t perm_idx{};
    if (!LoadShaderMeta(ar, program->info, sel.fetch_shader, spec, perm_idx)) {
        return false;
    }

    std::vector<u32> spv{};
    Storage::DataBase::Instance().Load(Storage::BlobType::ShaderBinary,
                                       Serialization::ShaderBinaryName(program->info.pgm_hash, perm_idx),
                                       spv);
    if (spv.empty()) {
        return false;
    }

    // Permutation hash depends on shader variation index. To prevent collisions, we need insert it
    // at the exact position rather than append

    vk::ShaderModule module{};

    // Do not publish a null Program when a cached module is rejected.
    auto it_pgm = program_cache.find(program->info.pgm_hash);
    if (it_pgm == program_cache.end()) {
        module = TryCompileCachedSPV(spv, instance.GetDevice());
        if (!module) return false;
        const auto hash = program->info.pgm_hash;
        it_pgm = program_cache.try_emplace(hash, std::move(program)).first;
        it_pgm.value()->InsertPermut(module, std::move(spec), perm_idx);
    } else {
        const auto& it = it_pgm.value()->FindPermut(spec);
        if (it != it_pgm.value()->modules.end()) {
            // A matching permutation is valid only at its original index. A different index means
            // the store holds entries from more than one cache generation, so this pipeline is
            // left to compile at runtime.
            const auto idx = std::distance(it_pgm.value()->modules.begin(), it);
            if (perm_idx != idx) {
                LOG_WARNING(Render_Vulkan,
                            "Cached permutation {} of {}_{:x} conflicts with index {}, skipping "
                            "preload",
                            perm_idx, program->info.hw_stage, program->info.pgm_hash, idx);
                return false;
            }
            module = it->module;
        } else {
            // An occupied index with another specialization is a stale cache entry.
            // Never overwrite a module already referenced by a preloaded pipeline.
            if (perm_idx < it_pgm.value()->modules.size() &&
                it_pgm.value()->modules[perm_idx].module) return false;
            module = TryCompileCachedSPV(spv, instance.GetDevice());
            if (!module) return false;
            spec.info = &it_pgm.value()->info;
            it_pgm.value()->InsertPermut(module, std::move(spec), perm_idx);
        }
    }

    // Detroit (2026-11-10), bindless materials: the fragment stage is selected before the vertex
    // stage, and a vertex program's material register was learned only at its first draw, so the
    // first draw of each one walked material 0 and could select (and save) a permutation for that
    // material's textures. A program from the cache is known from the start.
    if (const auto out = it_pgm.value()->info.srt_info.draw_value_out) {
        std::scoped_lock lock{Shader::Info::srt_draw_lock};
        Shader::Info::srt_draw_value_out[it_pgm.value()->info.pgm_hash] = out;
    }

    sel.infos[stage] = &it_pgm.value()->info;
    sel.modules[stage] = module;

    return true;
}

extern "C" void runtime_heap_checkpoint(const char* where); // God of War port: BB_HEAP_CHECKPOINTS

// Detroit (2026-12-21): preload progress for the host's HUD ("Preparing shaders: done / total")
// through the tlou_shader_warmup_status ABI. Only counters: the preload itself is unchanged.
namespace PreloadProgress {
std::atomic<u64> state{0}; // 0 not started, 1 preloading, 2 finished
std::atomic<u64> total{0}, done{0}, graphics{0}, compute{0}, stale{0}, elapsed_ms{0};
std::atomic<u64> reason{0}; // 0 preloaded, 1 no cache yet, 2 incompatible cache rebuilt, 3 disabled
std::chrono::steady_clock::time_point start;
void Finish(u64 why) {
    elapsed_ms = u64(std::chrono::duration_cast<std::chrono::milliseconds>(
                         std::chrono::steady_clock::now() - start)
                         .count());
    reason = why;
    state.store(2, std::memory_order_release);
}
} // namespace PreloadProgress

void PipelineCache::WarmUp() {
    PreloadProgress::start = std::chrono::steady_clock::now();
    if (!EmulatorSettings.IsPipelineCacheEnabled()) {
        PreloadProgress::Finish(3);
        return;
    }

    runtime_heap_checkpoint("warm-up start");
    Storage::DataBase::Instance().Open();

    // bbport: a cache is all of one format. Shader binaries are named by program and permutation
    // index, and the index is the order a session first met the permutation: when one format's
    // pipelines are not loaded (PipelineKeyVersion 8 -> 9), the session compiles everything again
    // in another order and writes other shaders under the same names. The pipelines kept from
    // either format then load the wrong shaders (flashing orange screen, Dozen crashing in
    // emit_intrinsic on 2026-10-31). Another version of any part therefore starts a new cache.
    const std::array<u32, 3> versions{Serialization::ShaderBinaryVersion,
                                      Serialization::ShaderMetaVersion,
                                      Serialization::PipelineKeyVersion};
    const auto start_cache = [&] {
        Storage::DataBase::Instance().FinishPreload();
        std::vector<u8> data(sizeof(profile));
        std::memcpy(data.data(), &profile, sizeof(profile));
        Storage::DataBase::Instance().Save(Storage::BlobType::ShaderProfile, "profile",
                                           std::move(data));
        data.resize(sizeof(versions));
        std::memcpy(data.data(), versions.data(), sizeof(versions));
        Storage::DataBase::Instance().Save(Storage::BlobType::ShaderProfile, "versions",
                                           std::move(data));
    };

    // Check if cache is compatible
    std::vector<u8> profile_data{};
    Storage::DataBase::Instance().Load(Storage::BlobType::ShaderProfile, "profile", profile_data);
    if (profile_data.empty()) {
        start_cache();
        PreloadProgress::Finish(1);
        return;
    }
    if (profile_data.size() != sizeof(Shader::Profile)) {
        LOG_WARNING(Render, "Pipeline cache profile has unexpected size ({} != {})",
                    profile_data.size(), sizeof(Shader::Profile));
    }
    Shader::Profile cached_profile{};
    if (profile_data.size() == sizeof(Shader::Profile)) {
        std::memcpy(&cached_profile, profile_data.data(), sizeof(cached_profile));
    }
    if (profile_data.size() != sizeof(Shader::Profile) || cached_profile != profile) {
        // bbport: upstream closed the cache for the session here, so it was never rewritten
        // and every later session compiled every shader again (stutters on each new area).
        // Start a fresh cache for this build and GPU instead.
        LOG_WARNING(Render, "Pipeline cache isn't compatible with current system: rebuilding it");
        Storage::DataBase::Instance().Clear();
        start_cache();
        PreloadProgress::Finish(2);
        return;
    }
    std::vector<u8> versions_data{};
    Storage::DataBase::Instance().Load(Storage::BlobType::ShaderProfile, "versions",
                                       versions_data);
    if (versions_data.size() != sizeof(versions) ||
        std::memcmp(versions_data.data(), versions.data(), sizeof(versions)) != 0) {
        std::printf("Pipeline cache: written by another cache format, starting a new one\n");
        Storage::DataBase::Instance().Clear();
        start_cache();
        PreloadProgress::Finish(2);
        return;
    }

    u32 num_pipelines{};
    u32 num_total_pipelines{};

    // bbport: the stages are read here, one after the other; the pipelines are then built on
    // all CPU cores (BuildPreloaded), where the driver spends nearly all of the preload's time.
    const auto preload_start = std::chrono::steady_clock::now();
    std::vector<PreloadJob> jobs;
    // TLOU: each pipeline is built right after its stages are read, as before 1.9.5, unless
    // BB_PRELOAD_THREADS asks for more than one thread. Collected first and built afterwards,
    // cached pipelines came out wrong on 2026-11-01 (Joel without his shirt and trousers) even
    // on one thread.
    if (const char* env = std::getenv("BB_PRELOAD_THREADS"); env && std::strtoul(env, nullptr, 10) > 1) {
        preload_jobs = &jobs;
    }
    // Debug (finding cached pipelines that draw wrong): BB_PRELOAD_RANGE=<first>-<last> preloads
    // only those blobs (0-based, in store order), BB_PRELOAD_KIND=compute|graphics only that kind.
    u32 range_first = 0, range_last = ~0u;
    if (const char* env = std::getenv("BB_PRELOAD_RANGE"); env && *env) {
        char* end{};
        range_first = u32(std::strtoul(env, &end, 10));
        range_last = end && *end == '-' ? u32(std::strtoul(end + 1, nullptr, 10)) : range_first;
    }
    PreloadProgress::total = Storage::DataBase::Instance().CountBlobs(Storage::BlobType::PipelineKey);
    PreloadProgress::state.store(1, std::memory_order_release);
    const char* kind_env = std::getenv("BB_PRELOAD_KIND");
    const int only_kind = !kind_env ? -1 : kind_env[0] == 'c' ? 1 : kind_env[0] == 'g' ? 0 : -1;
    Storage::DataBase::Instance().ForEachBlob(
        Storage::BlobType::PipelineKey, [&](std::vector<u8>&& data) {
            const u32 blob_index = num_total_pipelines++;
            if (blob_index < range_first || blob_index > range_last) {
                return;
            }

            Serialization::Archive ar{std::move(data)};
            Serialization::Reader pldata{ar};

            u32 version{};
            pldata.Read(version);
            if (version != Serialization::PipelineKeyVersion) {
                return;
            }

            u32 is_compute{};
            pldata.Read(is_compute);
            if (only_kind >= 0 && is_compute != u32(only_kind)) {
                return;
            }

            bool result{};
            if (is_compute) {
                result = LoadComputePipeline(ar);
            } else {
                result = LoadGraphicsPipeline(ar);
            }

            if (result) {
                ++num_pipelines;
                ++(is_compute ? PreloadProgress::compute : PreloadProgress::graphics);
            }
            // Built here unless BB_PRELOAD_THREADS collects them for BuildPreloaded.
            if (!preload_jobs) {
                ++PreloadProgress::done;
            }
        });

    preload_jobs = nullptr;
    num_pipelines -= BuildPreloaded(jobs);
    driver_cache_changes += num_pipelines;
    std::printf("Pipeline cache: preload took %.1f s\n",
                std::chrono::duration<double>(std::chrono::steady_clock::now() - preload_start)
                    .count());

    LOG_INFO(Render, "Preloaded {} pipelines", num_pipelines);
    std::printf("Pipeline cache: %u of %u pipelines preloaded\n", num_pipelines,
                num_total_pipelines);
    if (num_total_pipelines > num_pipelines) {
        LOG_WARNING(Render, "{} stale pipelines were found. Consider re-generating the cache",
                    num_total_pipelines - num_pipelines);
    }
    PreloadProgress::stale = num_total_pipelines - num_pipelines;
    PreloadProgress::done = PreloadProgress::total.load();
    PreloadProgress::Finish(0);

    runtime_heap_checkpoint("warm-up before FinishPreload");
    Storage::DataBase::Instance().FinishPreload();
    runtime_heap_checkpoint("warm-up end");
}

// The pipelines only use the device while they are built for the preload (no guest memory, no
// command buffers), and the driver's pipeline cache is synchronized by the driver.
u32 PipelineCache::BuildPreloaded(std::vector<PreloadJob>& jobs) {
    if (jobs.empty()) {
        return 0;
    }
    // TLOU (Dozen, Xbox): one by one unless BB_PRELOAD_THREADS says otherwise. Built on 6 threads
    // (2026-10-31) some cached pipelines came out wrong: the ground drew black until the next
    // start, and one thread fixed it. Which part is not thread-safe is not known yet.
    u32 threads = 1;
    if (const char* env = std::getenv("BB_PRELOAD_THREADS"); env && *env) {
        threads = std::clamp<u32>(u32(std::strtoul(env, nullptr, 10)), 1u, 64u);
    }
    threads = std::min<u32>(threads, u32(jobs.size()));

    std::atomic<size_t> next{0};
    const auto build = [&] {
        for (size_t i; (i = next.fetch_add(1, std::memory_order_relaxed)) < jobs.size();) {
            auto& job = jobs[i];
            PreloadProgress::done.fetch_add(1, std::memory_order_relaxed);
            if (job.compute) {
                job.compute_pipeline = std::make_unique<ComputePipeline>(
                    instance, scheduler, desc_heap, profile, *pipeline_cache, job.compute_key,
                    *job.infos[0], job.modules[0], job.compute_sdata, true);
            } else {
                job.graphics = std::make_unique<GraphicsPipeline>(
                    instance, scheduler, desc_heap, profile, job.graphics_key, *pipeline_cache,
                    job.infos, job.runtime_infos, job.fetch_shader, job.modules,
                    job.graphics_sdata, true);
            }
        }
    };
    {
        std::vector<std::jthread> pool;
        for (u32 t = 1; t < threads; ++t) {
            pool.emplace_back(build);
        }
        build();
    }

    // As before: a pipeline the driver could not build is left to compile at first use.
    u32 failed = 0;
    for (auto& job : jobs) {
        if (job.compute) {
            if (job.compute_pipeline && job.compute_pipeline->IsValid()) {
                compute_pipelines[job.compute_key] = std::move(job.compute_pipeline);
            } else {
                compute_pipelines.erase(job.compute_key);
                ++failed;
            }
        } else if (job.graphics && job.graphics->IsValid()) {
            graphics_pipelines[job.graphics_key] = std::move(job.graphics);
        } else {
            graphics_pipelines.erase(job.graphics_key);
            ++failed;
        }
    }
    std::printf("Pipeline cache: %zu pipelines built on %u threads\n", jobs.size(), threads);
    return failed;
}

void PipelineCache::Sync() {
    Storage::DataBase::Instance().Close();
}

} // namespace Vulkan

namespace Shader {

void Info::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer info{ar};

    info.Write(this, sizeof(InfoPersistent));
    info.Write(flattened_ud_buf);
    srt_info.Serialize(ar);
    // bbport (Dozen): the attributes a fragment shader reads pick what the rect/quad-list
    // geometry shader forwards. Without them, a program loaded from the cache gave every new
    // pipeline using it a geometry shader that forwarded nothing: one flat colour on screen
    // (black main menu, brown gameplay, 2026-11-01).
    info.Write(&loads, sizeof(loads));
}

bool Info::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader info{ar};

    info.Read(this, sizeof(Shader::InfoPersistent));
    info.Read(flattened_ud_buf);

    if (!srt_info.Deserialize(ar)) {
        return false;
    }
    info.Read(&loads, sizeof(loads));
    return true;
}

void Gcn::FetchShaderData::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer fetch{ar};
    ar.Grow(6 + attributes.size() * sizeof(VertexAttribute));

    fetch.Write(size);
    fetch.Write(vertex_offset_sgpr);
    fetch.Write(instance_offset_sgpr);
    fetch.Write(attributes);
}

bool Gcn::FetchShaderData::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader fetch{ar};

    fetch.Read(size);
    fetch.Read(vertex_offset_sgpr);
    fetch.Read(instance_offset_sgpr);
    fetch.Read(attributes);

    return true;
}

void PersistentSrtInfo::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer srt{ar};

    srt.Write(this, sizeof(*this));
    if (walker_func_size) {
        srt.Write(reinterpret_cast<void*>(walker_func), walker_func_size);
    }
}

bool PersistentSrtInfo::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader srt{ar};

    srt.Read(this, sizeof(*this));

    if (walker_func_size) {
        walker_func = RegisterWalkerCode(ar.CurrPtr(), walker_func_size);
        ar.Advance(walker_func_size);
    }

    return true;
}

void StageSpecialization::Serialize(Serialization::Archive& ar) const {
    Serialization::Writer spec{ar};

    spec.Write(start);
    spec.Write(runtime_info);

    spec.Write(bitset.to_string());

    if (fetch_shader_data) {
        spec.Write(sizeof(*fetch_shader_data));
        fetch_shader_data->Serialize(ar);
    } else {
        spec.Write(size_t{0});
    }

    spec.Write(vs_attribs);
    spec.Write(buffers);
    spec.Write(images);
    spec.Write(fmasks);
    spec.Write(samplers);
}

bool StageSpecialization::Deserialize(Serialization::Archive& ar) {
    Serialization::Reader spec{ar};

    spec.Read(start);
    spec.Read(runtime_info);
    // bbport: HwComputeRuntimeInfo::batched sits in what older caches wrote as padding, and
    // batched variants are only requested at run time.
    if (runtime_info.hw_stage == Shader::HwStage::Compute) {
        runtime_info.hw.cs.batched = false;
    }

    std::string bits{};
    spec.Read(bits);
    bitset = std::bitset<MaxStageResources>(bits);

    u64 fetch_data_size{};
    spec.Read(fetch_data_size);

    if (fetch_data_size) {
        Gcn::FetchShaderData fetch_data;
        fetch_data.Deserialize(ar);
        fetch_shader_data = fetch_data;
    }

    spec.Read(vs_attribs);
    spec.Read(buffers);
    spec.Read(images);
    spec.Read(fmasks);
    spec.Read(samplers);

    return true;
}

} // namespace Shader

// Detroit (2026-12-21): read by tlou194_uwp_entry.c. Layout of the host's ShaderWarmupStatus:
// state, total, done, graphics, compute, skipped (stale), deferred (always 0), elapsed ms, reason.
extern "C" uint32_t xstation_gpu_shader_preload(uint64_t* out, uint32_t count) {
    namespace P = Vulkan::PreloadProgress;
    if (!out || count < 9) {
        return 0;
    }
    out[0] = P::state.load(std::memory_order_acquire);
    out[1] = P::total;
    out[2] = P::done;
    out[3] = P::graphics;
    out[4] = P::compute;
    out[5] = P::stale;
    out[6] = 0;
    out[7] = out[0] == 2 ? P::elapsed_ms.load()
                         : u64(std::chrono::duration_cast<std::chrono::milliseconds>(
                                   std::chrono::steady_clock::now() - P::start)
                                   .count());
    out[8] = P::reason;
    for (uint32_t i = 9; i < count; ++i) {
        out[i] = 0;
    }
    return 1;
}
