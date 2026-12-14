# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the actual divergence classifier over a small cyclic SSA graph."""
from pathlib import Path
import os, subprocess, sys, tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'gpu/shadps4'
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    stub = p / 'shader_recompiler/ir'
    stub.mkdir(parents=True)
    (stub / 'breadth_first_search.h').write_text(r'''
#pragma once
#include <cstddef>
#include <optional>
#include <unordered_set>
#include <vector>
namespace Shader::IR {
enum class Attribute {GlobalInvocationId, LocalInvocationId, LocalInvocationIndex, SubgroupLtMask, WorkgroupId, WorkgroupIndex};
enum class Opcode {Other, Phi, GetAttributeU32, Memtime, LaneId, Ballot, GroupAny, ReadFirstLane, ReadLane, WaveMaxU32, InverseBallot, WriteLane, SharedAtomicIAdd32, SharedAtomicCmpSwap64, BufferAtomicIAdd32, BufferAtomicFCmpSwap32, ImageAtomicIAdd32, ImageAtomicCmpSwap32};
struct Inst {
    Opcode op;
    Attribute attr = Attribute::WorkgroupId;
    std::vector<const Inst*> children{};
    Opcode GetOpcode() const { return op; }
    struct Value {
        IR::Attribute attr;
        const IR::Inst* producer;
        IR::Attribute Attribute() const { return attr; }
        bool operator!=(const Value& rhs) const { return producer != rhs.producer || attr != rhs.attr; }
    };
    size_t NumArgs() const { return children.size(); }
    Value Arg(size_t i) const { return {attr, i < children.size() ? children[i] : nullptr}; }
};
struct U1 {
    const IR::Inst* ptr{};
    bool IsImmediate() const { return !ptr; }
    const IR::Inst* Inst() const { return ptr; }
};
template<class P> std::optional<bool> BreadthFirstSearch(const Inst* root, P predicate) {
    std::vector<const Inst*> pending{root};
    std::unordered_set<const Inst*> seen;
    for (size_t i = 0; i < pending.size(); ++i) {
        auto* node = pending[i];
        if (!node || !seen.insert(node).second) continue;
        if (auto result = predicate(node)) return result;
        pending.insert(pending.end(), node->children.begin(), node->children.end());
    }
    return std::nullopt;
}
}
''')
    c, exe = p / 'test.cpp', p / 'test'
    c.write_text(r'''
#include "shader_recompiler/ir/passes/workgroup_divergence.h"
#include <cassert>
using namespace Shader;
using namespace Shader::Optimization;
int main() {
    using O = IR::Opcode;
    using A = IR::Attribute;
    IR::Inst clock{O::Memtime};
    IR::Inst group{O::GetAttributeU32, A::WorkgroupId};
    IR::Inst uniform{O::Other, A::WorkgroupId, {&group}};
    IR::Inst clock_compare{O::Other, A::WorkgroupId, {&uniform, &clock}};
    IR::Inst deeper{O::Other, A::WorkgroupId, {&clock_compare}};
    assert(IsWorkgroupDivergent({&clock}));
    assert(IsWorkgroupDivergent({&clock_compare}));
    assert(IsWorkgroupDivergent({&deeper}));
    assert(!IsWorkgroupDivergent({&uniform}));
    assert(!IsWorkgroupDivergent({}));
    IR::Inst cycle{O::Other}; cycle.children = {&cycle, &uniform};
    assert(!IsWorkgroupDivergent({&cycle}));
    cycle.children.push_back(&clock);
    assert(IsWorkgroupDivergent({&cycle}));
    IR::Inst phi{O::Phi, A::WorkgroupId, {&clock, &clock}};
    assert(IsWorkgroupDivergent({&phi}));
    IR::Inst uniform_phi{O::Phi, A::WorkgroupId, {&group, &group}};
    assert(!IsWorkgroupDivergent({&uniform_phi}));
}
''')
    subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-I', str(p), '-I', str(root), str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True)
print('PASS: subgroup clock divergence, uniform values, cyclic graph and Phi propagation')
