#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Linux, GCC 14+, libfmt-dev and libboost-dev. No Vulkan device required.
set -euo pipefail
cd "$(dirname "$0")"
ir=../gpu/shadps4/shader_recompiler/ir
third=../gpu/third_party
tmp=$(mktemp -d)
trap 'rm -f "$tmp/spill"; rmdir "$tmp"' EXIT
"${CXX:-g++}" -std=c++23 -I../gpu/shim -I../gpu/shadps4 -I"$third/magic_enum/include" \
    -include algorithm -include bit -include cstring -include span \
    -ffunction-sections -fdata-sections -Wl,--gc-sections \
    test_detroit_spill.cpp "$ir"/{basic_block,ir_emitter,microinstruction,opcodes,type,value}.cpp \
    "$ir/../frontend/translate"/{data_share,translate}.cpp "$ir/passes/shared_memory_simplify_pass.cpp" \
    "$ir/passes/shared_memory_to_storage_pass.cpp" -lfmt -o "$tmp/spill"
"$tmp/spill"
