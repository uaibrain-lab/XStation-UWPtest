#include <cstdio>
// SPDX-FileCopyrightText: Copyright 2024 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <boost/container/static_vector.hpp>
#include "shader_recompiler/backend/spirv/emit_spirv_instructions.h"
#include "shader_recompiler/backend/spirv/spirv_emit_context.h"
#include "shader_recompiler/ir/microinstruction.h"

namespace Shader::Backend::SPIRV {

struct ImageOperands {
    void Add(spv::ImageOperandsMask new_mask, Id value) {
        if (!Sirit::ValidId(value)) {
            return;
        }
        mask = static_cast<spv::ImageOperandsMask>(static_cast<u32>(mask) |
                                                   static_cast<u32>(new_mask));
        operands.push_back(value);
    }
    void Add(spv::ImageOperandsMask new_mask, Id value1, Id value2) {
        mask = static_cast<spv::ImageOperandsMask>(static_cast<u32>(mask) |
                                                   static_cast<u32>(new_mask));
        operands.push_back(value1);
        operands.push_back(value2);
    }

    void AddOffset(EmitContext& ctx, const IR::Value& offset,
                   bool can_use_runtime_offsets = false) {
        if (offset.IsEmpty()) {
            return;
        }
        if (offset.IsImmediate()) {
            const s32 operand = offset.U32();
            Add(spv::ImageOperandsMask::ConstOffset, ctx.ConstS32(operand));
            return;
        }
        IR::Inst* const inst{offset.Inst()};
        if (inst->AreAllArgsImmediates()) {
            switch (inst->GetOpcode()) {
            case IR::Opcode::CompositeConstructU32x2:
                Add(spv::ImageOperandsMask::ConstOffset,
                    ctx.ConstS32(static_cast<s32>(inst->Arg(0).U32()),
                                 static_cast<s32>(inst->Arg(1).U32())));
                return;
            case IR::Opcode::CompositeConstructU32x3:
                Add(spv::ImageOperandsMask::ConstOffset,
                    ctx.ConstS32(static_cast<s32>(inst->Arg(0).U32()),
                                 static_cast<s32>(inst->Arg(1).U32()),
                                 static_cast<s32>(inst->Arg(2).U32())));
                return;
            default:
                break;
            }
        }
        if (can_use_runtime_offsets) {
            Add(spv::ImageOperandsMask::Offset, ctx.Def(offset));
        } else {
            LOG_WARNING(Render_Vulkan,
                        "Runtime offset provided to unsupported image sample instruction");
        }
    }

    void AddDerivatives(EmitContext& ctx, Id derivatives_dx, Id derivatives_dy) {
        if (!Sirit::ValidId(derivatives_dx) || !Sirit::ValidId(derivatives_dy)) {
            return;
        }
        Add(spv::ImageOperandsMask::Grad, derivatives_dx, derivatives_dy);
    }

    spv::ImageOperandsMask mask{};
    boost::container::static_vector<Id, 4> operands;
};

// Detroit (2026-11-08): sampling an integer texture. Vulkan on the PC takes it; D3D12 (Dozen on the Xbox)
// rejects the whole shader ("sample_* instructions require resource to be declared to return UNORM,
// SNORM or FLOAT"), so the shader is never built: cs 0x6769a3fd and 0x9747d69d, which assemble the lit
// picture, were skipped (intro black, chapter 1 too dark). Integer textures have no filtering, so this
// is a point texel read with guest sampler addressing; BB_INT_FETCH=0: off.
static bool IntegerSampleAsFetch(EmitContext& ctx, u32 handle) {
    static const bool enabled = [] {
        const char* env = std::getenv("BB_INT_FETCH");
        return !(env && env[0] == '0');
    }();
    const auto& texture = ctx.images[handle & 0xFFFF];
    if (!enabled || !texture.is_integer || texture.is_storage) return false;
    switch (texture.view_type) {
    case AmdGpu::ImageType::Color1D:
    case AmdGpu::ImageType::Color1DArray:
    case AmdGpu::ImageType::Color2D:
    case AmdGpu::ImageType::Color2DArray:
    case AmdGpu::ImageType::Color3D:
        return true;
    default:
        return false;
    }
}

// Spatial dimensions exclude the array layer, which is never normalized.
static u32 IntegerSpatialDimensions(AmdGpu::ImageType type) {
    switch (type) {
    case AmdGpu::ImageType::Color1D:
    case AmdGpu::ImageType::Color1DArray: return 1;
    case AmdGpu::ImageType::Color2D:
    case AmdGpu::ImageType::Color2DArray: return 2;
    case AmdGpu::ImageType::Color3D: return 3;
    default: UNREACHABLE();
    }
}
static bool IntegerArray(AmdGpu::ImageType type) {
    return type == AmdGpu::ImageType::Color1DArray || type == AmdGpu::ImageType::Color2DArray;
}

// Integer texture sampling on Dozen must use point texel fetches.
// Address each axis with its guest sampler mode, then bound the final index.
// Built-in border colors are returned without performing an out-of-bounds fetch.
// Custom borders use opaque black, as on the host without custom-border support.
static Id IntegerFetch(EmitContext& ctx, u32 handle, Id coords, Id lod_f, const IR::Value& offset,
                       bool gather = false, s32 tap_x = 0, s32 tap_y = 0) {
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    ctx.AddCapability(spv::Capability::ImageQuery);
    const Id levels = ctx.OpImageQueryLevels(ctx.U32[1], image);
    const Id last_level = ctx.OpISub(ctx.U32[1],
        ctx.OpUMax(ctx.U32[1], levels, ctx.u32_one_value), ctx.u32_one_value);
    const Id safe_lod = ctx.OpSelect(ctx.F32[1], ctx.OpIsNan(ctx.U1[1], lod_f),
                                      ctx.f32_zero_value, lod_f);
    const auto sampler = ctx.info.samplers[handle >> 16].GetSharp(ctx.info);
    const Id last_f = ctx.OpConvertUToF(ctx.F32[1], last_level);
    const Id max_lod = ctx.OpFMin(ctx.F32[1], last_f, ctx.ConstF32(sampler.MaxLod()));
    const Id min_lod = ctx.OpFMin(ctx.F32[1], max_lod, ctx.ConstF32(sampler.MinLod()));
    const Id bounded_lod = ctx.OpFClamp(ctx.F32[1], safe_lod, min_lod, max_lod);
    // Integer formats cannot blend between mip levels. Use the nearest level.
    const Id rounded_lod = ctx.OpFloor(ctx.F32[1],
        ctx.OpFAdd(ctx.F32[1], bounded_lod, ctx.ConstF32(0.5f)));
    const Id lod = gather || sampler.mip_filter.Value() == AmdGpu::MipFilter::None
        ? ctx.u32_zero_value : ctx.OpConvertFToU(ctx.U32[1],
            ctx.OpFClamp(ctx.F32[1], rounded_lod, ctx.f32_zero_value, last_f));
    const u32 spatial = IntegerSpatialDimensions(texture.view_type);
    const bool array = IntegerArray(texture.view_type);
    const u32 components = spatial + (array ? 1u : 0u);
    const Id size = ctx.OpImageQuerySizeLod(ctx.U32[components], image, lod);
    const Id size_f = ctx.OpConvertUToF(ctx.F32[components], size);
    const Id offsets = offset.IsEmpty()
        ? ctx.ConstantNull(ctx.S32[spatial]) : ctx.OpBitcast(ctx.S32[spatial], ctx.Def(offset));
    const auto extract = [&](Id value, Id scalar_type, u32 count, u32 component) {
        return count == 1 ? value : ctx.OpCompositeExtract(scalar_type, value, component);
    };
    const auto axis = [&](u32 component, AmdGpu::ClampMode mode) -> std::pair<Id, Id> {
        const Id type = ctx.F32[1];
        const Id z = ctx.f32_zero_value, o = ctx.ConstF32(1.f);
        const Id two = ctx.ConstF32(2.f);
        const Id dimension = ctx.OpFMax(type, o, extract(size_f, type, components, component));
        const Id last = ctx.OpFSub(type, dimension, o);
        Id coord = extract(coords, type, components, component);
        const bool repeat = mode == AmdGpu::ClampMode::Wrap;
        const bool mirror = mode == AmdGpu::ClampMode::Mirror;
        const bool mirror_once = mode == AmdGpu::ClampMode::MirrorOnceLastTexel ||
            mode == AmdGpu::ClampMode::MirrorOnceHalfBorder ||
            mode == AmdGpu::ClampMode::MirrorOnceBorder;
        Id invalid = ctx.OpIsNan(ctx.U1[1], coord);
        if (repeat || mirror) {
            invalid = ctx.OpLogicalOr(ctx.U1[1], invalid, ctx.OpIsInf(ctx.U1[1], coord));
        }
        coord = ctx.OpSelect(type, invalid, z, coord);
        // Reduce periodic coordinates before scaling to avoid float overflow.
        if (repeat || mirror) coord = ctx.OpFMod(type, coord, repeat ? o : two);
        if (mirror_once) coord = ctx.OpFAbs(type, coord);
        Id delta = ctx.OpConvertSToF(type, extract(offsets, ctx.S32[1], spatial, component));
        Id position = ctx.OpFMul(type, coord, dimension);
        if (gather) {
            // Gather samples the 2x2 footprint of linear filtering, not nearest.
            position = ctx.OpFSub(type, position, ctx.ConstF32(0.5f));
            delta = ctx.OpFAdd(type, delta, ctx.ConstF32(static_cast<float>(component == 0 ? tap_x : tap_y)));
        }
        Id index = ctx.OpFAdd(type, ctx.OpFloor(type, position), delta);
        if (repeat) {
            index = ctx.OpFMod(type, index, dimension);
        } else if (mirror) {
            const Id period = ctx.OpFMul(type, dimension, two);
            const Id folded = ctx.OpFMod(type, index, period);
            index = ctx.OpFMin(type, folded, ctx.OpFSub(type, ctx.OpFSub(type, period, o), folded));
        }
        // Point sampling selects a texel, or the border if the addressed
        // texel is outside the image. Preserve this predicate before clamping.
        // Half-border uses the same nearest-texel convention as the host's
        // existing clamp-to-border approximation.
        const bool border = mode == AmdGpu::ClampMode::ClampBorder ||
            mode == AmdGpu::ClampMode::ClampHalfBorder ||
            mode == AmdGpu::ClampMode::MirrorOnceBorder ||
            mode == AmdGpu::ClampMode::MirrorOnceHalfBorder;
        const Id outside = border
            ? ctx.OpLogicalOr(ctx.U1[1], ctx.OpFOrdLessThan(ctx.U1[1], index, z),
                              ctx.OpFOrdGreaterThanEqual(ctx.U1[1], index, dimension))
            : Id{};
        const Id bounded = ctx.OpConvertFToU(ctx.U32[1], ctx.OpFClamp(type, index, z, last));
        return {bounded, outside};
    };
    std::array<Id, 3> indices{};
    const std::array modes{sampler.clamp_x.Value(), sampler.clamp_y.Value(), sampler.clamp_z.Value()};
    Id outside{};
    for (u32 c = 0; c < spatial; ++c) {
        const auto [index, border] = axis(c, modes[c]);
        indices[c] = index;
        if (Sirit::ValidId(border)) {
            outside = Sirit::ValidId(outside)
                ? ctx.OpLogicalOr(ctx.U1[1], outside, border) : border;
        }
    }
    if (array) {
        const Id type = ctx.F32[1];
        const Id layer = extract(coords, type, components, spatial);
        const Id count = extract(size_f, type, components, spatial);
        const Id safe = ctx.OpSelect(type, ctx.OpIsNan(ctx.U1[1], layer),
                                      ctx.f32_zero_value, layer);
        const Id rounded = ctx.OpFloor(type, ctx.OpFAdd(type, safe, ctx.ConstF32(0.5f)));
        const Id last = ctx.OpFMax(type, ctx.f32_zero_value,
                                   ctx.OpFSub(type, count, ctx.ConstF32(1.f)));
        indices[spatial] = ctx.OpConvertFToU(ctx.U32[1],
            ctx.OpFClamp(type, rounded, ctx.f32_zero_value, last));
    }
    const Id texel_coords = components == 1 ? indices[0] :
        components == 2 ? ctx.OpCompositeConstruct(ctx.U32[2], indices[0], indices[1]) :
        ctx.OpCompositeConstruct(ctx.U32[3], indices[0], indices[1], indices[2]);
    const std::array<Id, 1> operands{lod};
    const Id sampled = ctx.OpImageFetch(texture.data_types->Get(4), image, texel_coords,
                                        spv::ImageOperandsMask::Lod, operands);
    const Id value = ctx.OpBitcast(ctx.U32[4], sampled);
    if (!Sirit::ValidId(outside)) {
        return ctx.OpBitcast(ctx.F32[4], value);
    }
    const auto border_type = sampler.border_color_type.Value();
    // These are integer values, not the bit patterns of 1.0f. A bitcast
    // into the IR's F32x4 carrier is performed only after selecting them.
    const u32 rgb = border_type == AmdGpu::BorderColor::White ? 1u : 0u;
    const u32 alpha = border_type == AmdGpu::BorderColor::TransparentBlack ? 0u : 1u;
    if (border_type == AmdGpu::BorderColor::Custom) {
        LOG_WARNING(Render_Vulkan, "Integer texture custom border color unavailable, using opaque black");
    }
    const auto component = [&](u32 c) {
        return ctx.OpSelect(ctx.U32[1], outside, ctx.ConstU32(c == 3 ? alpha : rgb),
                            ctx.OpCompositeExtract(ctx.U32[1], value, c));
    };
    const Id result = ctx.OpCompositeConstruct(ctx.U32[4], component(0), component(1),
                                                component(2), component(3));
    return ctx.OpBitcast(ctx.F32[4], result);
}

// Convert normalized derivatives to texel-space footprint, then choose a
// mip from log2(max(length(dx), length(dy))). No sampled-image operation
// is needed to determine LOD for integer formats on Dozen.
static Id IntegerGradientLod(EmitContext& ctx, u32 handle, Id dx, Id dy) {
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    ctx.AddCapability(spv::Capability::ImageQuery);
    const u32 spatial = IntegerSpatialDimensions(texture.view_type);
    const u32 components = spatial + (IntegerArray(texture.view_type) ? 1u : 0u);
    const Id dimensions = ctx.OpConvertUToF(ctx.F32[components],
        ctx.OpImageQuerySizeLod(ctx.U32[components], image, ctx.u32_zero_value));
    const auto length_squared = [&](Id derivative) {
        Id sum = ctx.f32_zero_value;
        for (u32 c = 0; c < spatial; ++c) {
            const Id d = spatial == 1 ? derivative :
                ctx.OpCompositeExtract(ctx.F32[1], derivative, c);
            const Id dim = components == 1 ? dimensions :
                ctx.OpCompositeExtract(ctx.F32[1], dimensions, c);
            const Id scaled = ctx.OpFMul(ctx.F32[1], d, dim);
            sum = ctx.OpFAdd(ctx.F32[1], sum, ctx.OpFMul(ctx.F32[1], scaled, scaled));
        }
        return sum;
    };
    const Id rho2 = ctx.OpFMax(ctx.F32[1], length_squared(dx), length_squared(dy));
    const Id positive = ctx.OpFMax(ctx.F32[1], rho2, ctx.ConstF32(1.17549435e-38f));
    return ctx.OpFMul(ctx.F32[1], ctx.OpLog2(ctx.F32[1], positive), ctx.ConstF32(0.5f));
}

Id EmitImageHandle(EmitContext& ctx, Id, Id) {
    UNREACHABLE_MSG("Unreachable instruction");
}

Id EmitImageSampleRaw(EmitContext& ctx, IR::Inst* inst, u32 handle, Id address1, Id address2,
                      Id address3, Id address4) {
    UNREACHABLE_MSG("Unreachable instruction");
}

Id EmitImageSampleImplicitLod(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id bias,
                              const IR::Value& offset) {
    const unsigned index=handle&0xffff,si=handle>>16;
    if(!ctx.IsNullImage(handle) && ctx.images[index].is_integer &&
       (ctx.info.pgm_hash==0xff56b297ULL || ctx.info.pgm_hash==0xf95941f6ULL)) {
        const auto image=ctx.info.images[index].GetSharp(ctx.info);
        const auto samp=ctx.info.samplers[si].GetSharp(ctx.info);
        const bool exact_point_case=ctx.images[index].view_type==AmdGpu::ImageType::Color2D &&
            !ctx.images[index].is_storage && image.base_level==0 && image.last_level==0 &&
            samp.clamp_x.Value()==AmdGpu::ClampMode::ClampLastTexel &&
            samp.clamp_y.Value()==AmdGpu::ClampMode::ClampLastTexel &&
            samp.xy_mag_filter.Value()==AmdGpu::Filter::Point &&
            samp.xy_min_filter.Value()==AmdGpu::Filter::Point &&
            !samp.force_unnormalized.Value() && !Sirit::ValidId(bias) && offset.IsEmpty();
        if (exact_point_case) {
            return IntegerFetch(ctx, handle, coords, ctx.f32_zero_value, offset);
        }
    }
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    if (IntegerSampleAsFetch(ctx, handle)) {
        Id lod = ctx.f32_zero_value;
        if (ctx.sw_stage == SwStage::Fragment) {
            const auto view_type = ctx.images[handle & 0xFFFF].view_type;
            const u32 spatial = IntegerSpatialDimensions(view_type);
            Id spatial_coords = coords;
            if (IntegerArray(view_type)) {
                const Id x = ctx.OpCompositeExtract(ctx.F32[1], coords, 0u);
                spatial_coords = spatial == 1 ? x : ctx.OpCompositeConstruct(ctx.F32[2],
                    x, ctx.OpCompositeExtract(ctx.F32[1], coords, 1u));
            }
            lod = IntegerGradientLod(ctx, handle, ctx.OpDPdx(ctx.F32[spatial], spatial_coords),
                                     ctx.OpDPdy(ctx.F32[spatial], spatial_coords));
            const auto sampler = ctx.info.samplers[handle >> 16].GetSharp(ctx.info);
            lod = ctx.OpFAdd(ctx.F32[1], lod, ctx.ConstF32(sampler.LodBias()));
            if (Sirit::ValidId(bias)) lod = ctx.OpFAdd(ctx.F32[1], lod, bias);
        } else if (Sirit::ValidId(bias)) {
            lod = bias;
        }
        return IntegerFetch(ctx, handle, coords, lod, offset);
    }
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id result_type = texture.data_types->Get(4);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    ImageOperands operands;
    operands.Add(spv::ImageOperandsMask::Bias, bias);
    operands.AddOffset(ctx, offset);
    const Id sample = ctx.OpImageSampleImplicitLod(result_type, sampled_image, coords,
                                                   operands.mask, operands.operands);
    return texture.is_integer ? ctx.OpBitcast(ctx.F32[4], sample) : sample;
}

Id EmitImageSampleExplicitLod(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id lod,
                              const IR::Value& offset) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    if (IntegerSampleAsFetch(ctx, handle)) {
        return IntegerFetch(ctx, handle, coords, lod, offset);
    }
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id result_type = texture.data_types->Get(4);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    ImageOperands operands;
    operands.Add(spv::ImageOperandsMask::Lod, lod);
    operands.AddOffset(ctx, offset);
    const Id sample = ctx.OpImageSampleExplicitLod(result_type, sampled_image, coords,
                                                   operands.mask, operands.operands);
    return texture.is_integer ? ctx.OpBitcast(ctx.F32[4], sample) : sample;
}

Id EmitImageSampleDrefImplicitLod(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id dref,
                                  Id bias, const IR::Value& offset) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id result_type = texture.data_types->Get(1);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    ImageOperands operands;
    operands.Add(spv::ImageOperandsMask::Bias, bias);
    operands.AddOffset(ctx, offset);
    const Id sample = ctx.OpImageSampleDrefImplicitLod(result_type, sampled_image, coords, dref,
                                                       operands.mask, operands.operands);
    const Id sample_typed = texture.is_integer ? ctx.OpBitcast(ctx.F32[1], sample) : sample;
    return ctx.OpCompositeConstruct(ctx.F32[4], sample_typed, ctx.f32_zero_value,
                                    ctx.f32_zero_value, ctx.f32_zero_value);
}

Id EmitImageSampleDrefExplicitLod(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id dref,
                                  Id lod, const IR::Value& offset) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id result_type = texture.data_types->Get(1);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    ImageOperands operands;
    operands.Add(spv::ImageOperandsMask::Lod, lod);
    operands.AddOffset(ctx, offset);
    const Id sample = ctx.OpImageSampleDrefExplicitLod(result_type, sampled_image, coords, dref,
                                                       operands.mask, operands.operands);
    const Id sample_typed = texture.is_integer ? ctx.OpBitcast(ctx.F32[1], sample) : sample;
    return ctx.OpCompositeConstruct(ctx.F32[4], sample_typed, ctx.f32_zero_value,
                                    ctx.f32_zero_value, ctx.f32_zero_value);
}

Id EmitImageGather(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords,
                   const IR::Value& offset) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    if (IntegerSampleAsFetch(ctx, handle) &&
        IntegerSpatialDimensions(texture.view_type) == 2) {
        const u32 comp = inst->Flags<IR::TextureInstInfo>().gather_comp.Value();
        // Vulkan gather component order: (i0,j1), (i1,j1), (i1,j0), (i0,j0).
        // Each tap gets independent wrap/clamp/border handling and keeps
        // the same array layer. Gather uses the base level of the image view.
        const auto tap = [&](s32 x, s32 y) {
            const Id sample = IntegerFetch(ctx, handle, coords, ctx.f32_zero_value,
                                           offset, true, x, y);
            return ctx.OpCompositeExtract(ctx.F32[1], sample, comp);
        };
        return ctx.OpCompositeConstruct(ctx.F32[4], tap(0, 1), tap(1, 1),
                                        tap(1, 0), tap(0, 0));
    }
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id result_type = texture.data_types->Get(4);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    const u32 comp = inst->Flags<IR::TextureInstInfo>().gather_comp.Value();
    ImageOperands operands;
    operands.AddOffset(ctx, offset, true);
    const Id texels = ctx.OpImageGather(result_type, sampled_image, coords, ctx.ConstU32(comp),
                                        operands.mask, operands.operands);
    return texture.is_integer ? ctx.OpBitcast(ctx.F32[4], texels) : texels;
}

Id EmitImageGatherDref(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords,
                       const IR::Value& offset, Id dref) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id result_type = texture.data_types->Get(4);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    ImageOperands operands;
    operands.AddOffset(ctx, offset, true);
    const Id texels = ctx.OpImageDrefGather(result_type, sampled_image, coords, dref, operands.mask,
                                            operands.operands);
    return texture.is_integer ? ctx.OpBitcast(ctx.F32[4], texels) : texels;
}

Id EmitImageQueryDimensions(EmitContext& ctx, IR::Inst* inst, u32 handle, Id lod, bool has_mips) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.U32[4]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const auto sharp = ctx.info.images[handle & 0xFFFF].GetSharp(ctx.info);
    const Id zero = ctx.u32_zero_value;
    const auto mips{[&] { return has_mips ? ctx.OpImageQueryLevels(ctx.U32[1], image) : zero; }};
    const bool uses_lod{texture.view_type != AmdGpu::ImageType::Color2DMsaa && !texture.is_storage};
    const auto query{[&](Id type) {
        return uses_lod ? ctx.OpImageQuerySizeLod(type, image, lod)
                        : ctx.OpImageQuerySize(type, image);
    }};
    switch (texture.view_type) {
    case AmdGpu::ImageType::Color1D:
        return ctx.OpCompositeConstruct(ctx.U32[4], query(ctx.U32[1]), zero, zero, mips());
    case AmdGpu::ImageType::Color1DArray:
    case AmdGpu::ImageType::Color2D:
    case AmdGpu::ImageType::Color2DMsaa:
        return ctx.OpCompositeConstruct(ctx.U32[4], query(ctx.U32[2]), zero, mips());
    case AmdGpu::ImageType::Color2DArray:
    case AmdGpu::ImageType::Color3D:
        return ctx.OpCompositeConstruct(ctx.U32[4], query(ctx.U32[3]), mips());
    default:
        UNREACHABLE_MSG("SPIR-V Instruction");
    }
}

Id EmitImageQueryLod(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[2]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    const Id zero{ctx.f32_zero_value};
    return ctx.OpImageQueryLod(ctx.F32[2], sampled_image, coords);
}

Id EmitImageGradient(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id derivatives_dx,
                     Id derivatives_dy, const IR::Value& offset, Id extra) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    const auto flags = inst->Flags<IR::TextureInstInfo>();
    if (!flags.is_depth && IntegerSampleAsFetch(ctx, handle)) {
        Id lod = IntegerGradientLod(ctx, handle, derivatives_dx, derivatives_dy);
        if (flags.has_lod_clamp) {
            lod = ctx.OpFMax(ctx.F32[1], lod, ctx.OpCompositeExtract(ctx.F32[1], extra, 0u));
        }
        return IntegerFetch(ctx, handle, coords, lod, offset);
    }
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id image = ctx.OpLoad(texture.image_type, texture.id);
    const Id sampler = ctx.OpLoad(ctx.sampler_type, ctx.samplers[handle >> 16]);
    const Id sampled_image = ctx.OpSampledImage(texture.sampled_type, image, sampler);
    ImageOperands operands;
    operands.AddDerivatives(ctx, derivatives_dx, derivatives_dy);
    operands.AddOffset(ctx, offset);
    const auto info = inst->Flags<IR::TextureInstInfo>();
    if (info.is_depth) {
        const Id dref = ctx.OpCompositeExtract(ctx.F32[1], extra, 1u);
        const Id sample = ctx.OpImageSampleDrefExplicitLod(
            texture.data_types->Get(1), sampled_image, coords, dref, operands.mask, operands.operands);
        const Id typed = texture.is_integer ? ctx.OpBitcast(ctx.F32[1], sample) : sample;
        return ctx.OpCompositeConstruct(ctx.F32[4], typed, ctx.f32_zero_value,
                                        ctx.f32_zero_value, ctx.f32_zero_value);
    }
    const Id sample = ctx.OpImageSampleExplicitLod(texture.data_types->Get(4), sampled_image,
                                                   coords, operands.mask, operands.operands);
    return texture.is_integer ? ctx.OpBitcast(ctx.F32[4], sample) : sample;
}

Id EmitImageRead(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id lod, Id ms) {
    if (ctx.IsNullImage(handle)) return ctx.ConstantNull(ctx.F32[4]);
    const auto& texture = ctx.images[handle & 0xFFFF];
    const Id color_type = texture.data_types->Get(4);
    ImageOperands operands;
    Id texel;
    if (!texture.is_storage) {
        const Id image = ctx.OpLoad(texture.image_type, texture.id);
        if (texture.view_type == AmdGpu::ImageType::Color2DMsaa) {
            // GCN hardware wraps out-of-range MSAA sample indices
            if (Sirit::ValidId(ms)) {
                const Id sample_count = ctx.OpImageQuerySamples(ctx.U32[1], image);
                const Id wrapped_ms = ctx.OpUMod(ctx.U32[1], ms, sample_count);
                operands.Add(spv::ImageOperandsMask::Sample, wrapped_ms);
            }
        } else {
            if (Sirit::ValidId(ms)) {
                LOG_ERROR(Render_Recompiler, "image is not MS but ms operand is provided");
            }
            operands.Add(spv::ImageOperandsMask::Lod, lod);
            operands.Add(spv::ImageOperandsMask::Sample, ms);
        }
        texel = ctx.OpImageFetch(color_type, image, coords, operands.mask, operands.operands);
    } else {
        Id image_ptr = texture.id;
        if (ctx.profile.supports_image_load_store_lod) {
            operands.Add(spv::ImageOperandsMask::Lod, lod);
        } else if (Sirit::ValidId(lod)) {
#if 1
            // It's confusing what interactions will cause this code path so leave it as
            // unreachable until a case is found.
            // Normally IMAGE_LOAD_MIP should translate -> OpImageFetch
            UNREACHABLE_MSG("Unsupported ImageRead with Lod");
#else
            LOG_WARNING(Render, "Fallback for ImageRead with LOD");
            ASSERT(texture.mip_fallback_mode == MipStorageFallbackMode::DynamicIndex);
            const Id single_image_ptr_type =
                ctx.TypePointer(spv::StorageClass::UniformConstant, texture.image_type);
            image_ptr = ctx.OpAccessChain(single_image_ptr_type, image_ptr, std::array{lod});
#endif
        }
        const Id image = ctx.OpLoad(texture.image_type, image_ptr);
        texel = ctx.OpImageRead(color_type, image, coords, operands.mask, operands.operands);
    }
    return texture.is_integer ? ctx.OpBitcast(ctx.F32[4], texel) : texel;
}

void EmitImageWrite(EmitContext& ctx, IR::Inst* inst, u32 handle, Id coords, Id lod, Id ms,
                    Id color) {
    if (ctx.IsNullImage(handle)) return;
    const auto& texture = ctx.images[handle & 0xFFFF];
    Id image_ptr = texture.id;
    const Id color_type = texture.data_types->Get(4);
    ImageOperands operands;
    operands.Add(spv::ImageOperandsMask::Sample, ms);
    if (ctx.profile.supports_image_load_store_lod) {
        operands.Add(spv::ImageOperandsMask::Lod, lod);
    } else if (Sirit::ValidId(lod)) {
        LOG_WARNING(Render, "Fallback for ImageWrite with LOD");
        ASSERT(texture.mip_fallback_mode == MipStorageFallbackMode::DynamicIndex);
        const Id single_image_ptr_type =
            ctx.TypePointer(spv::StorageClass::UniformConstant, texture.image_type);
        image_ptr = ctx.OpAccessChain(single_image_ptr_type, image_ptr, std::array{lod});
    }
    const Id image = ctx.OpLoad(texture.image_type, image_ptr);
    const Id texel = texture.is_integer ? ctx.OpBitcast(color_type, color) : color;
    ctx.OpImageWrite(image, coords, texel, operands.mask, operands.operands);
}

Id EmitCubeFaceIndex(EmitContext& ctx, IR::Inst* inst, Id cube_coords) {
    if (ctx.profile.supports_native_cube_calc) {
        return ctx.OpCubeFaceIndexAMD(ctx.F32[1], cube_coords);
    } else {
        UNREACHABLE_MSG("SPIR-V Instruction");
    }
}

} // namespace Shader::Backend::SPIRV
