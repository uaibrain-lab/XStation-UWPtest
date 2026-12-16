// SPDX-FileCopyrightText: Copyright 2024 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#pragma once

#include <stdexcept>

#include "common/object_pool.h"
#include "shader_recompiler/ir/basic_block.h"
#include "shader_recompiler/ir/program.h"

namespace Shader {

struct Profile;
struct RuntimeInfo;

// bbport (2026-12-15, from Detroit 15a9b07): an explicitly unsupported guest instruction is not
// an internal invariant failure. It rejects this shader (draws/dispatches using it are skipped)
// instead of asserting, which shut the emulator down. Derived from std::runtime_error so the
// existing catch (const std::exception&) handlers of the translation workers take it too.
struct TranslationRejected : std::runtime_error {
    TranslationRejected() : std::runtime_error("guest shader translation rejected") {}
};
inline void RejectFailedTranslation(bool failed) {
    if (failed) {
        throw TranslationRejected{};
    }
}

struct Pools {
    static constexpr u32 InstPoolSize = 8192;
    static constexpr u32 BlockPoolSize = 32;

    Common::ObjectPool<IR::Inst> inst_pool;
    Common::ObjectPool<IR::Block> block_pool;

    explicit Pools() : inst_pool{InstPoolSize}, block_pool{BlockPoolSize} {}

    void ReleaseContents() {
        block_pool.ReleaseContents();
        inst_pool.ReleaseContents();
    }
};

[[nodiscard]] IR::Program TranslateProgram(const std::span<const u32>& code, Pools& pools,
                                           Info& info, RuntimeInfo& runtime_info,
                                           const Profile& profile);

} // namespace Shader
