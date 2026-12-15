// SPDX-FileCopyrightText: Copyright 2024 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <cstdlib>
#include <unordered_set>
#include <vector>
#include "shader_recompiler/ir/breadth_first_search.h"
#include "shader_recompiler/ir/ir_emitter.h"
#include "shader_recompiler/ir/program.h"
// After the IR headers: workgroup_divergence.h uses IR::Inst and IR::Opcode without including them.
#include "shader_recompiler/ir/passes/workgroup_divergence.h"
#include "shader_recompiler/profile.h"

namespace Shader::Optimization {

static bool IsLoadShared(const IR::Inst& inst) {
    return inst.GetOpcode() == IR::Opcode::LoadSharedU16 ||
           inst.GetOpcode() == IR::Opcode::LoadSharedU32 ||
           inst.GetOpcode() == IR::Opcode::LoadSharedU64;
}

static bool IsWriteShared(const IR::Inst& inst) {
    const IR::Opcode opcode = inst.GetOpcode();
    if (opcode >= IR::Opcode::SharedAtomicIAdd32 && opcode <= IR::Opcode::SharedAtomicCmpSwap64) {
        return !inst.Flags<bool>();
    }
    return opcode == IR::Opcode::WriteSharedU16 || opcode == IR::Opcode::WriteSharedU32 ||
           opcode == IR::Opcode::WriteSharedU64;
}

// Inserts barriers when a shared memory write and read occur in the same basic block.
static void EmitBarrierInBlock(IR::Block* block) {
    enum class BarrierAction : u32 {
        None,
        BarrierOnWrite,
        BarrierOnRead,
        BarrierOnAccess,
    };
    BarrierAction action{};
    for (IR::Inst& inst : block->Instructions()) {
        const auto opcode = inst.GetOpcode();
        // An existing workgroup control barrier already completes pending LDS
        // accesses. Memory-only barriers do not rendezvous all invocations.
        if (opcode == IR::Opcode::Barrier) {
            action = BarrierAction::None;
            continue;
        }
        // LDS atomics read the old value and write the new one. Treat them as
        // both kinds of access, not just stores, across physical subgroups.
        if (opcode >= IR::Opcode::SharedAtomicIAdd32 &&
            opcode <= IR::Opcode::SharedAtomicCmpSwap64 && !inst.Flags<bool>()) {
            if (action != BarrierAction::None) {
                IR::IREmitter ir{*block, IR::Block::InstructionList::s_iterator_to(inst)};
                ir.Barrier();
            }
            action = BarrierAction::BarrierOnAccess;
            continue;
        }
        if (IsLoadShared(inst)) {
            if (action == BarrierAction::BarrierOnRead || action == BarrierAction::BarrierOnAccess) {
                IR::IREmitter ir{*block, IR::Block::InstructionList::s_iterator_to(inst)};
                ir.Barrier();
            }
            action = BarrierAction::BarrierOnWrite;
            continue;
        }
        if (IsWriteShared(inst)) {
            if (action == BarrierAction::BarrierOnWrite || action == BarrierAction::BarrierOnAccess) {
                IR::IREmitter ir{*block, IR::Block::InstructionList::s_iterator_to(inst)};
                ir.Barrier();
            }
            action = BarrierAction::BarrierOnRead;
        }
    }
    if (action != BarrierAction::None) {
        // Branch terminators are emitted separately from the IR instruction list.
        // Synchronize after the last shared access, not before the last instruction.
        IR::IREmitter ir{*block};
        ir.Barrier();
    }
}

using NodeSet = std::unordered_set<const IR::Block*>;

// Collect blocks which may execute after some invocations have returned.
// A return in a loop can also affect earlier blocks on the next iteration.
// This is deliberately conservative: the pass must not add collectives there.
static NodeSet FindPartialExitBlocks(const IR::AbstractSyntaxList& syntax_list) {
    using Type = IR::AbstractSyntaxNode::Type;
    std::vector<bool> conditionals;
    std::vector<size_t> loop_starts;
    size_t divergence_depth = 0;
    size_t first_unsafe = syntax_list.size();
    for (size_t index = 0; index < syntax_list.size(); ++index) {
        const auto& node = syntax_list[index];
        switch (node.type) {
        case Type::If: {
            const bool divergent = IsWorkgroupDivergent(node.data.if_node.cond);
            conditionals.push_back(divergent);
            divergence_depth += divergent;
            break;
        }
        case Type::EndIf:
            ASSERT(!conditionals.empty());
            divergence_depth -= conditionals.back();
            conditionals.pop_back();
            break;
        case Type::Loop:
            loop_starts.push_back(index);
            break;
        case Type::Repeat:
            ASSERT(!loop_starts.empty());
            loop_starts.pop_back();
            break;
        case Type::Return:
            if (divergence_depth != 0 || !loop_starts.empty()) {
                first_unsafe = std::min(first_unsafe,
                    loop_starts.empty() ? index : loop_starts.front());
            }
            break;
        default:
            break;
        }
    }
    NodeSet blocks;
    for (size_t index = first_unsafe; index < syntax_list.size(); ++index) {
        const auto& node = syntax_list[index];
        if (node.type == Type::Block) {
            blocks.emplace(node.data.block);
        }
    }
    return blocks;
}

static void EmitBarrierAtBlockStart(IR::Block* block) {
    auto insert_point = std::ranges::find_if_not(block->Instructions(), IR::IsPhi);
    IR::IREmitter ir{*block, insert_point};
    ir.Barrier();
}

// Inserts a barrier after divergent conditional blocks to avoid undefined
// behavior when some threads write and others read from shared memory.
static void EmitBarrierInMergeBlock(const IR::AbstractSyntaxNode::Data& data,
                                    NodeSet& divergence_end, u32& divergence_depth,
                                    const NodeSet& partial_exit_blocks) {
    const IR::U1 cond = data.if_node.cond;
    if (IsWorkgroupDivergent(cond)) {
        if (divergence_depth == 0 && !partial_exit_blocks.contains(data.if_node.merge)) {
            EmitBarrierAtBlockStart(data.if_node.merge);
        }
        ++divergence_depth;
        divergence_end.emplace(data.if_node.merge);
    }
}

// A barrier inside a loop is invalid when different invocations leave on different iterations.
// Mark such loops so their shared-memory synchronization can be deferred to the merge block.
static NodeSet FindDivergentLoops(const IR::AbstractSyntaxList& syntax_list) {
    NodeSet divergent_loops;
    std::vector<bool> conditional_scopes;
    size_t divergent_depth = 0;
    for (const IR::AbstractSyntaxNode& node : syntax_list) {
        switch (node.type) {
        case IR::AbstractSyntaxNode::Type::If: {
            const bool divergent = IsWorkgroupDivergent(node.data.if_node.cond);
            conditional_scopes.push_back(divergent);
            divergent_depth += divergent;
            break;
        }
        case IR::AbstractSyntaxNode::Type::EndIf:
            ASSERT(!conditional_scopes.empty());
            divergent_depth -= conditional_scopes.back();
            conditional_scopes.pop_back();
            break;
        case IR::AbstractSyntaxNode::Type::Repeat:
            if (IsWorkgroupDivergent(node.data.repeat.cond)) {
                divergent_loops.emplace(node.data.repeat.merge);
            }
            break;
        case IR::AbstractSyntaxNode::Type::Break:
            // A uniform break inside a divergent branch is not a uniform exit.
            if (divergent_depth != 0 || IsWorkgroupDivergent(node.data.break_node.cond)) {
                divergent_loops.emplace(node.data.break_node.merge);
            }
            break;
        default:
            break;
        }
    }
    return divergent_loops;
}

static constexpr u32 GcnSubgroupSize = 64;

void SharedMemoryBarrierPass(IR::Program& program, const RuntimeInfo& runtime_info,
                             const Profile& profile) {
    if (program.info.hw_stage != HwStage::Compute) {
        return;
    }
    const auto& cs_info = runtime_info.hw.cs;
    const u32 shared_memory_size = cs_info.shared_memory_size;
    const u32 threadgroup_size =
        cs_info.workgroup_size[0] * cs_info.workgroup_size[1] * cs_info.workgroup_size[2];
    // The compiler can only omit barriers when the local workgroup size is the same as the HW
    // subgroup.
    if (shared_memory_size == 0 || threadgroup_size != GcnSubgroupSize ||
        !profile.needs_lds_barriers) {
        return;
    }
    using Type = IR::AbstractSyntaxNode::Type;
    u32 divergence_depth{};
    NodeSet divergence_end;
    const NodeSet divergent_loops = FindDivergentLoops(program.syntax_list);
    const NodeSet partial_exit_blocks = FindPartialExitBlocks(program.syntax_list);
    // God of War port (2026-11-03): a divergent if at depth 0 after whose merge no invocation
    // touches shared memory again (a bounds check around the whole shader: God of War's tile-list
    // builder cs 0x417fd8da, `if (tile_x < tiles_x && tile_y < tiles_y) { ... }` on a 240x135
    // grid) counts as uniform: the invocations that skip it only run to the end and exit, and
    // exited invocations do not hold a workgroup barrier back (NVIDIA, AMD). Without barriers
    // inside it, the second 32-lane half read the variants' list bases from shared memory
    // before the first half wrote them: 11,519 tiles missing from the lighting's tile lists and
    // 7,301 listed twice (the checkerboard). BB_LDS_TAIL_IF=1: opt-in legacy experiment.
    static const bool tail_if_on = [] {
        const char* env = std::getenv("BB_LDS_TAIL_IF");
        return env && env[0] == '1';
    }();
    const auto is_tail_if = [&](size_t index) {
        const IR::Block* merge = program.syntax_list[index].data.if_node.merge;
        bool after_merge = false;
        for (size_t i = index + 1; i < program.syntax_list.size(); ++i) {
            const IR::AbstractSyntaxNode& n = program.syntax_list[i];
            if (n.type != Type::Block) {
                continue;
            }
            after_merge |= n.data.block == merge;
            if (!after_merge) {
                continue;
            }
            for (const IR::Inst& inst : n.data.block->Instructions()) {
                if (IsLoadShared(inst) || IsWriteShared(inst)) {
                    return false;
                }
            }
        }
        return after_merge;
    };
    for (size_t index = 0; index < program.syntax_list.size(); ++index) {
        const IR::AbstractSyntaxNode& node = program.syntax_list[index];
        if (node.type == Type::EndIf) {
            if (divergence_end.contains(node.data.end_if.merge)) {
                --divergence_depth;
            }
            continue;
        }
        // Check if branch depth is zero, we don't want to insert barrier in potentially divergent
        // code.
        if (node.type == Type::If) {
            if (tail_if_on && divergence_depth == 0 && IsWorkgroupDivergent(node.data.if_node.cond) &&
                is_tail_if(index)) {
                continue;
            }
            EmitBarrierInMergeBlock(node.data, divergence_end, divergence_depth, partial_exit_blocks);
            continue;
        }
        if (node.type == Type::Loop && divergent_loops.contains(node.data.loop.merge)) {
            ++divergence_depth;
            continue;
        }
        if (node.type == Type::Repeat && divergent_loops.contains(node.data.repeat.merge)) {
            ASSERT(divergence_depth > 0);
            --divergence_depth;
            if (divergence_depth == 0 && !partial_exit_blocks.contains(node.data.repeat.merge)) {
                EmitBarrierAtBlockStart(node.data.repeat.merge);
            }
            continue;
        }
        if (node.type == Type::Block && divergence_depth == 0 &&
            !partial_exit_blocks.contains(node.data.block)) {
            EmitBarrierInBlock(node.data.block);
        }
    }
}

} // namespace Shader::Optimization
