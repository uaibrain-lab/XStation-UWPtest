// SPDX-FileCopyrightText: Copyright 2026 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <vector>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <set>
#include <string>
#include <magic_enum/magic_enum.hpp>
#include "common/logging/classes.h"
#include "shader_recompiler/info.h"
#include "shader_recompiler/ir/basic_block.h"
#include "shader_recompiler/ir/breadth_first_search.h"
#include "shader_recompiler/ir/passes/workgroup_divergence.h"
#include "shader_recompiler/ir/ir_emitter.h"
#include "shader_recompiler/ir/program.h"
#include "shader_recompiler/profile.h"

namespace Shader::Optimization {

static std::vector<IR::Block*> FindUniformBlocks(const IR::Program& program) {
    using Type = IR::AbstractSyntaxNode::Type;

    struct ConditionalScope {
        const IR::Block* merge;
        bool divergent;
    };

    std::vector<IR::Block*> blocks;
    std::vector<ConditionalScope> conditionals;
    std::vector<const IR::Block*> loops;
    u32 divergence_depth{};
    bool partial_exit = false;
    for (const IR::AbstractSyntaxNode& node : program.syntax_list) {
        switch (node.type) {
        case Type::If: {
            const bool divergent = IsWorkgroupDivergent(node.data.if_node.cond);
            conditionals.push_back({node.data.if_node.merge, divergent});
            divergence_depth += static_cast<u32>(divergent);
            break;
        }
        case Type::EndIf:
            ASSERT(!conditionals.empty() && conditionals.back().merge == node.data.end_if.merge);
            divergence_depth -= static_cast<u32>(conditionals.back().divergent);
            conditionals.pop_back();
            break;
        case Type::Loop:
            loops.push_back(node.data.loop.merge);
            break;
        case Type::Repeat:
            if (loops.empty() || loops.back() != node.data.repeat.merge) {
                return {};
            }
            loops.pop_back();
            break;
        case Type::Return:
            // A partially exited workgroup cannot safely use subsequent LDS
            // collectives. Loop iterations can also have different active lanes.
            partial_exit |= divergence_depth != 0 || !loops.empty();
            break;
        case Type::Block:
            if (!partial_exit && divergence_depth == 0 && loops.empty()) {
                blocks.push_back(node.data.block);
            }
            break;
        default:
            break;
        }
    }
    if (!conditionals.empty() || !loops.empty()) {
        return {};
    }
    return blocks;
}

void LowerWave64BallotPass(IR::Program& program, const RuntimeInfo& runtime_info,
                           const Profile& profile) {
    if (program.info.hw_stage != HwStage::Compute || profile.subgroup_size != 32) {
        return;
    }

    const auto [size_x, size_y, size_z] = runtime_info.hw.cs.workgroup_size;
    const u32 num_threads = size_x * size_y * size_z;
    if (num_threads <= 32) {
        return;
    }

    std::vector<IR::Inst*> worklist;
    // BB_WAVE64_EXTRA=1: the InverseBallot / ReadFirstLane lowerings below (experiment).
    static const bool wave64_extra = [] {
        const char* env = std::getenv("BB_WAVE64_EXTRA");
        return env && env[0] == '1';
    }();
    const auto uniform_blocks = FindUniformBlocks(program);
    for (IR::Block* block : program.blocks) {
        const bool is_uniform = std::ranges::contains(uniform_blocks, block);
        const auto push_worklist = [&](IR::Inst& inst) {
            if (is_uniform) {
                worklist.push_back(&inst);
            } else {
                LOG_WARNING(Render_Recompiler, "{} instruction in non uniform control flow",
                            inst.GetOpcode());
                // God of War port (2026-11-03): printed once per shader (the log drops it): such
                // an instruction sees 32 lanes of the 64.
                static std::mutex said_lock;
                static std::set<std::pair<u64, IR::Opcode>> said;
                std::scoped_lock lock{said_lock};
                if (said.emplace(program.info.pgm_hash, inst.GetOpcode()).second) {
                    std::printf("Wave64: shader %#llx: %s in non-uniform control flow is not "
                                "lowered\n",
                                static_cast<unsigned long long>(program.info.pgm_hash),
                                std::string(magic_enum::enum_name(inst.GetOpcode())).c_str());
                }
            }
        };
        for (IR::Inst& inst : block->Instructions()) {
            if (inst.GetOpcode() == IR::Opcode::ReadLane) {
                // Dynamic SGPR indices can address either half of a guest wave.
                // The scratch lowering below already masks and bounds the index.
                // Keep the same uniform-control-flow guard for both forms.
                push_worklist(inst);
            } else if (inst.GetOpcode() == IR::Opcode::Ballot) {
                const auto is_unpack = [](const IR::Use& use) {
                    return use.user->GetOpcode() == IR::Opcode::UnpackUint2x32;
                };
                if (std::ranges::any_of(inst.Uses(), is_unpack)) {
                    push_worklist(inst);
                }
            } else if (inst.GetOpcode() == IR::Opcode::GetAttributeU32 &&
                       inst.Arg(0).Attribute() == IR::Attribute::SubgroupLtMask) {
                worklist.push_back(&inst);
            } else if (wave64_extra && inst.GetOpcode() == IR::Opcode::InverseBallot) {
                // God of War port (2026-11-03), experiment, off: InverseBallot testing bit
                // (index & 63). Wrong as a rule: exec masks from Ballots left native hold each
                // subgroup's own 32 lanes in the low word, which the native InverseBallot
                // matches; lowering it broke the frame (posterized colours, boot59w64).
                worklist.push_back(&inst);
            } else if (wave64_extra && inst.GetOpcode() == IR::Opcode::ReadFirstLane) {
                // Experiment, off: ReadFirstLane in uniform blocks as lane 0 of the 64.
                push_worklist(inst);
            }
        }
    }
    const u32 scratch_base = Common::AlignUp(runtime_info.hw.cs.shared_memory_size, sizeof(u64));
    // Filter LDS-dependent operations before classifying mask provenance.
    // A ballot which cannot be lowered must be classified as native.
    const auto needs_scratch = [](const IR::Inst* inst) {
        const auto op = inst->GetOpcode();
        return op == IR::Opcode::Ballot || op == IR::Opcode::ReadLane ||
               op == IR::Opcode::ReadFirstLane;
    };
    if (std::ranges::any_of(worklist, needs_scratch)) {
        // Each invocation owns a word, avoiding concurrent non-atomic writes.
        const u32 scratch_size = num_threads * sizeof(u32);
        if (scratch_base > profile.max_shared_memory_size ||
            scratch_size > profile.max_shared_memory_size - scratch_base) {
            LOG_WARNING(Render_Recompiler, "Insufficient shared memory for wave64 LDS operations; retaining arithmetic masks");
            std::erase_if(worklist, needs_scratch);
        } else {
            program.info.shared_memory_scratch_size =
                scratch_base + scratch_size - runtime_info.hw.cs.shared_memory_size;
        }
    }
    // God of War port (2026-11-03): an InverseBallot over a mask built from lowered Ballots (64-lane
    // masks) tests the bit of the invocation's lane in the 64-lane wave. Left native it tested bits
    // 0..31 in both halves: in the tile-list builder (cs 0x417fd8da) lanes 32-40 took the bits of
    // lanes 0-8 ("id < 9 && count > 0"), added garbage counts with the global atomic and broke the
    // tile lists of the tiled lighting (the checkerboard). Masks from Ballots left native (32-lane,
    // per subgroup) keep the native InverseBallot, which matches them. BB_WAVE64_INVBALLOT=0: off.
    static const bool invballot_on = [] {
        const char* env = std::getenv("BB_WAVE64_INVBALLOT");
        return !(env && env[0] == '0');
    }();
    if (invballot_on && !wave64_extra) {
        std::set<const IR::Inst*> lowered_ballots;
        for (const IR::Inst* inst : worklist) {
            if (inst->GetOpcode() == IR::Opcode::Ballot ||
                inst->GetOpcode() == IR::Opcode::GetAttributeU32) {
                lowered_ballots.insert(inst);
            }
        }
        // Leaves of the mask: lowered (64-lane) or native (32-lane) Ballots; other values are
        // neutral (immediates, saved masks). Through 64-bit bitwise ops and selects only.
        const auto classify = [&](const IR::Value& root, bool& lowered, bool& native) {
            std::vector<IR::Value> stack{root};
            std::set<const IR::Inst*> seen;
            while (!stack.empty()) {
                const IR::Value v = stack.back();
                stack.pop_back();
                const IR::Inst* inst = v.TryInst();
                if (!inst || !seen.insert(inst).second) {
                    continue;
                }
                switch (inst->GetOpcode()) {
                case IR::Opcode::Ballot:
                    (lowered_ballots.contains(inst) ? lowered : native) = true;
                    break;
                case IR::Opcode::GetAttributeU32:
                    lowered |= lowered_ballots.contains(inst);
                    break;
                case IR::Opcode::SelectU32:
                case IR::Opcode::SelectU64:
                    // The condition selects a mask; it is not part of the mask.
                    stack.push_back(inst->Arg(1));
                    stack.push_back(inst->Arg(2));
                    break;
                case IR::Opcode::BitwiseAnd32:
                case IR::Opcode::BitwiseOr32:
                case IR::Opcode::BitwiseXor32:
                case IR::Opcode::BitwiseNot32:
                case IR::Opcode::BitwiseAnd64:
                case IR::Opcode::BitwiseOr64:
                case IR::Opcode::BitwiseXor64:
                case IR::Opcode::BitwiseNot64:
                case IR::Opcode::PackUint2x32:
                case IR::Opcode::UnpackUint2x32:
                case IR::Opcode::CompositeConstructU32x2:
                case IR::Opcode::CompositeExtractU32x2:
                case IR::Opcode::Phi:
                    for (size_t i = 0; i < inst->NumArgs(); ++i) {
                        stack.push_back(inst->Arg(i));
                    }
                    break;
                default:
                    break;
                }
            }
        };
        u32 lowered_count = 0, total = 0, mixed = 0;
        for (IR::Block* block : program.blocks) {
            for (IR::Inst& inst : block->Instructions()) {
                if (inst.GetOpcode() != IR::Opcode::InverseBallot) {
                    continue;
                }
                bool lowered = false, native = false;
                classify(inst.Arg(0), lowered, native);
                ++total;
                mixed += lowered && native;
                if (lowered && !native) {
                    worklist.push_back(&inst);
                    ++lowered_count;
                }
            }
        }
        if (total) {
            static std::mutex said_lock;
            static std::set<u64> said;
            std::scoped_lock lock{said_lock};
            if (said.insert(program.info.pgm_hash).second) {
                std::printf("Wave64: shader %#llx: %u of %u InverseBallot of 64-lane masks "
                            "lowered (%u mixed)\n",
                            static_cast<unsigned long long>(program.info.pgm_hash), lowered_count,
                            total, mixed);
            }
        }
    }
    if (worklist.empty()) {
        return;
    }


    for (IR::Inst* inst : worklist) {
        LOG_INFO(Render_Recompiler, "Lowering {} instruction for wave64", inst->GetOpcode());
        IR::IREmitter ir{*inst->GetParent(), IR::Block::InstructionList::s_iterator_to(*inst)};
        const IR::U32 invocation_index = ir.GetAttributeU32(IR::Attribute::LocalInvocationIndex);
        const IR::U32 wave_base = ir.BitwiseAnd(invocation_index, ir.Imm32(~63u));
        const auto scratch_at = [&](const IR::U32& index) -> IR::U32 {
            return ir.IAdd(ir.Imm32(scratch_base), ir.ShiftLeftLogical(index, ir.Imm32(2u)));
        };
        const IR::U32 own_offset = scratch_at(invocation_index);
        // Never form an out-of-bounds shared load, even in a partially
        // populated final wave. A nonexistent lane contributes zero.
        const auto read_lane = [&](const IR::U32& index) -> IR::U32 {
            const IR::U32 safe_index = ir.UMin(index, ir.Imm32(num_threads - 1));
            const IR::U32 value{ir.LoadShared(32, false, scratch_at(safe_index))};
            return IR::U32{ir.Select(ir.ILessThan(index, ir.Imm32(num_threads), false),
                                     value, ir.Imm32(0u))};
        };
        if (inst->GetOpcode() == IR::Opcode::Ballot) {
            const IR::U64 full = ir.Ballot(IR::U1{inst->Arg(0)});
            const IR::U32 mask_low{ir.CompositeExtract(ir.UnpackUint2x32(full), 0)};
            ir.WriteShared(32, mask_low, own_offset);
            ir.Barrier();
            const IR::U32 low = read_lane(wave_base);
            const IR::U32 high = read_lane(ir.IAdd(wave_base, ir.Imm32(32u)));
            const IR::U64 mask = ir.PackUint2x32(ir.CompositeConstruct(low, high));
            ir.Barrier();
            inst->ReplaceUsesWithAndRemove(mask);
        } else if (inst->GetOpcode() == IR::Opcode::ReadLane) {
            const IR::U32 lane = ir.BitwiseAnd(IR::U32{inst->Arg(1)}, ir.Imm32(63u));
            ir.WriteShared(32, IR::U32{inst->Arg(0)}, own_offset);
            ir.Barrier();
            const IR::U32 value = read_lane(ir.IAdd(wave_base, lane));
            ir.Barrier();
            inst->ReplaceUsesWithAndRemove(value);
        } else if (inst->GetOpcode() == IR::Opcode::InverseBallot) {
            const IR::U32 lane = ir.BitwiseAnd(invocation_index, ir.Imm32(63));
            const IR::Value words = ir.UnpackUint2x32(IR::U64{inst->Arg(0)});
            const IR::U32 low{ir.CompositeExtract(words, 0)}, high{ir.CompositeExtract(words, 1)};
            const IR::U32 word{
                ir.Select(ir.IGreaterThanEqual(lane, ir.Imm32(32u), false), high, low)};
            const IR::U32 bit{ir.BitwiseAnd(
                ir.ShiftRightLogical(word, ir.BitwiseAnd(lane, ir.Imm32(31u))), ir.Imm32(1u))};
            inst->ReplaceUsesWithAndRemove(ir.INotEqual(bit, ir.Imm32(0u)));
        } else if (inst->GetOpcode() == IR::Opcode::ReadFirstLane) {
            ir.WriteShared(32, IR::U32{inst->Arg(0)}, own_offset);
            ir.Barrier();
            const IR::U32 value = read_lane(wave_base);
            ir.Barrier();
            inst->ReplaceUsesWithAndRemove(value);
        } else if (inst->GetOpcode() == IR::Opcode::GetAttributeU32 &&
                   inst->Arg(0).Attribute() == IR::Attribute::SubgroupLtMask) {
            const IR::U32 subgroup_invocation_id = ir.BitwiseAnd(invocation_index, ir.Imm32(63));
            const IR::U64 mask = ir.ISub(
                ir.ShiftLeftLogical(ir.Imm64(u64{1}), subgroup_invocation_id), ir.Imm64(u64{1}));
            inst->ReplaceUsesWithAndRemove(
                ir.CompositeExtract(ir.UnpackUint2x32(mask), inst->Arg(1).U32()));
        }
    }
}

// God of War port (2026-11-03): v_writelane_b32 writes one lane of a VGPR and keeps the others.
// The SPIR-V backend emitted 0 for every lane (EmitWriteLane was a stub), wiping the register:
// God of War's tiled lighting (cs 0xf028e7c5 and its seven variants, 8 writelanes each) builds
// per-lane data with it, and its tiles came out dark (the checkerboard). The lane is the 64-lane
// wave's where compute waves are emulated on 32-lane subgroups, else the subgroup's.
void LowerWriteLanePass(IR::Program& program, const RuntimeInfo& runtime_info,
                        const Profile& profile) {
    // Always lower WriteLane, including dynamic lane indices. Leaving it
    // disabled used to send the instruction to a zero-returning backend stub.
    bool wave64_index = false;
    if (program.info.hw_stage == HwStage::Compute && profile.subgroup_size != 64) {
        const auto [size_x, size_y, size_z] = runtime_info.hw.cs.workgroup_size;
        wave64_index = size_x * size_y * size_z > 32;
    }
    std::vector<IR::Inst*> worklist;
    for (IR::Block* block : program.blocks) {
        for (IR::Inst& inst : block->Instructions()) {
            if (inst.GetOpcode() == IR::Opcode::WriteLane) {
                worklist.push_back(&inst);
            }
        }
    }
    for (IR::Inst* inst : worklist) {
        IR::IREmitter ir{*inst->GetParent(), IR::Block::InstructionList::s_iterator_to(*inst)};
        const IR::U32 lane_id =
            wave64_index ? IR::U32{ir.BitwiseAnd(
                               ir.GetAttributeU32(IR::Attribute::LocalInvocationIndex), ir.Imm32(63u))}
                         : ir.LaneId();
        const IR::U32 old_value{inst->Arg(0)}, write_value{inst->Arg(1)}, lane{inst->Arg(2)};
        const IR::U32 result{ir.Select(ir.IEqual(lane_id, lane), write_value, old_value)};
        inst->ReplaceUsesWithAndRemove(result);
    }
}

// Detroit (2026-11-08): the GCN way of writing "the largest value across the wave":
//   x = max(x, x of lane ^ 16); ... ^ 8; ... ^ 4; ... ^ 2; ... ^ 1;
//   m = max(lane 0 of x, lane 32 of x)     (the two 32-lane halves)
// The lighting shaders (ps 0x1c1c5e51, 0x905f5a28, 0x608569f6...) do the matching lanes' work with m and
// repeat. GCN lanes that left the loop still hold 0 there (exec is forced on for the first write). In the
// port they have left the loop and are inactive, so a shuffle or a broadcast reads garbage from them; when
// the garbage wins no lane matches, nothing advances and the wave spins to the loop guard (4096 rounds):
// 65 ms a frame on the PC's Chloe menu. Each such ReadLane becomes a real wave maximum over the active
// lanes. BB_WAVE_MAX=0: off.
static bool MatchWaveMaxChain(const IR::Inst* value, IR::Value& base) {
    static constexpr u32 masks[]{1, 2, 4, 8, 16};
    for (const u32 mask : masks) {
        if (!value || value->GetOpcode() != IR::Opcode::UMax32) {
            return false;
        }
        const IR::Inst* a = value->Arg(0).TryInst();
        const IR::Inst* b = value->Arg(1).TryInst();
        const bool b_shuffle = b && b->GetOpcode() == IR::Opcode::ShuffleXor;
        const bool a_shuffle = a && a->GetOpcode() == IR::Opcode::ShuffleXor;
        if (!a_shuffle && !b_shuffle) {
            return false;
        }
        const IR::Inst* shuffle = b_shuffle ? b : a;
        const IR::Value other = b_shuffle ? value->Arg(0) : value->Arg(1);
        if (!shuffle->Arg(1).IsImmediate() || shuffle->Arg(1).U32() != mask ||
            shuffle->Arg(0) != other) {
            return false;
        }
        base = other;
        value = other.TryInst();
    }
    return true;
}

void WaveMaxPatternPass(IR::Program& program) {
    static const bool enabled = [] {
        const char* env = std::getenv("BB_WAVE_MAX");
        return !(env && env[0] == '0');
    }();
    if (!enabled) {
        return;
    }
    u32 replaced = 0;
    for (IR::Block* block : program.blocks) {
        for (auto it = block->Instructions().begin(); it != block->Instructions().end(); ++it) {
            IR::Inst& inst = *it;
            if (inst.GetOpcode() != IR::Opcode::ReadLane || !inst.Arg(1).IsImmediate() ||
                (inst.Arg(1).U32() != 0 && inst.Arg(1).U32() != 32)) {
                continue;
            }
            IR::Value base;
            if (!MatchWaveMaxChain(inst.Arg(0).TryInst(), base)) {
                continue;
            }
            IR::IREmitter ir{*block, it};
            inst.ReplaceUsesWith(ir.WaveMaxU32(IR::U32{base}));
            ++replaced;
        }
    }
    if (replaced != 0) {
        static std::mutex said_lock;
        static std::set<u64> said;
        std::scoped_lock lock{said_lock};
        if (said.insert(program.info.pgm_hash).second) {
            std::printf("Wave maximum: shader %#llx: %u reads replaced\n",
                        static_cast<unsigned long long>(program.info.pgm_hash), replaced);
        }
    }
}

} // namespace Shader::Optimization
