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
            if (inst->GetOpcode() == IR::Opcode::LaneId) return true;
            if (inst->GetOpcode() == IR::Opcode::GetAttributeU32 &&
                IsInvocationVaryingAttribute(inst->Arg(0).Attribute())) return true;
            return std::nullopt;
        }).value_or(false);
}
} // namespace Shader::Optimization
