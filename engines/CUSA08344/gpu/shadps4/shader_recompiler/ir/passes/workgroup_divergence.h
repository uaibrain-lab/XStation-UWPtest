// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include "shader_recompiler/ir/breadth_first_search.h"

namespace Shader::Optimization {

// These system values can differ across invocations in a single workgroup.
// WorkgroupId/WorkgroupIndex are intentionally not included.
constexpr bool IsInvocationVaryingAttribute(IR::Attribute attr) {
    switch (attr) {
    case IR::Attribute::GlobalInvocationId:
    case IR::Attribute::LocalInvocationId:
    case IR::Attribute::LocalInvocationIndex:
    case IR::Attribute::SubgroupLtMask:
        return true;
    default:
        return false;
    }
}

inline bool IsWorkgroupDivergent(const IR::U1& condition) {
    if (condition.IsImmediate()) return false;
    return IR::BreadthFirstSearch(condition.Inst(),
        [](const IR::Inst* inst) -> std::optional<bool> {
            // Subgroup results need not agree across the two hardware waves
            // of a GCN workgroup, even with uniform explicit operands.
            switch (inst->GetOpcode()) {
            case IR::Opcode::LaneId:
            case IR::Opcode::Ballot:
            case IR::Opcode::GroupAny:
            case IR::Opcode::ReadFirstLane:
            case IR::Opcode::ReadLane:
            case IR::Opcode::WaveMaxU32:
            case IR::Opcode::InverseBallot:
                return true;
            default:
                break;
            }
            // Phi operands alone do not encode the control dependency selecting
            // their incoming edge. Different constants can therefore vary per
            // invocation even when no operand depends on a lane ID.
            // Until edge uniformity is proven, reject distinct incoming values.
            if (inst->GetOpcode() == IR::Opcode::Phi && inst->NumArgs() > 1) {
                const auto first = inst->Arg(0);
                for (size_t i = 1; i < inst->NumArgs(); ++i) {
                    if (inst->Arg(i) != first) return true;
                }
            }
            if (inst->GetOpcode() == IR::Opcode::GetAttributeU32 &&
                IsInvocationVaryingAttribute(inst->Arg(0).Attribute())) return true;
            return std::nullopt;
        }).value_or(false);
}
} // namespace Shader::Optimization
