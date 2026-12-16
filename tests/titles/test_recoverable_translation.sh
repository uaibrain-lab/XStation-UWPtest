#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Usage: test_recoverable_translation.sh CUSA07408|CUSA00552. Linux, GCC 14+, fmt, boost.
set -euo pipefail
title=${1:?title}
cd "$(dirname "$0")"
gpu=../../engines/$title/gpu
ir=$gpu/shadps4/shader_recompiler/ir
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
defs=()
[[ $title == CUSA00552 ]] && defs+=(-DXSTATION_TITLE_TLOU)
"${CXX:-g++}" -std=c++23 "${defs[@]}" -I"$gpu/shim" -I"$gpu/shadps4" -I"$gpu/third_party/magic_enum/include" \
    -include algorithm -include bit -include cstring -include span \
    -ffunction-sections -fdata-sections -Wl,--gc-sections \
    test_recoverable_translation.cpp "$ir"/{basic_block,ir_emitter,microinstruction,opcodes,type,value}.cpp \
    "$ir/../frontend/translate"/*.cpp "$ir/../frontend/fetch_shader.cpp" -lfmt -o "$tmp/t"
"$tmp/t"
