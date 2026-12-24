#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Linux/WSL: translate every extracted guest shader and validate the SPIR-V.
#   bash run.sh <folder with *.bin from shaders_NNN.zip> [work dir]
# Needs: g++-14 make spirv-tools libfmt-dev libzydis-dev libvulkan-dev libboost-dev libspdlog-dev
# Never commit the *.bin or *.spv files: they come from the game.
set -euo pipefail
bins=$(cd -- "$1" && pwd); work=${2:-/tmp/detroit-corpus}; mkdir -p "$work/o"; work=$(cd -- "$work" && pwd)
here=$(cd -- "$(dirname -- "$0")" && pwd); export G=$(cd -- "$here/../../gpu" && pwd) W=$work
T=$G/third_party
export F="-std=c++23 -O1 -w -I$G/shim -I$G/shadps4 -I$T/magic_enum/include -I$T/sirit/include -I$T/sirit/src -I$T/sirit/externals/SPIRV-Headers/include -I$T/xbyak -I$T/half/include -I$T/half -I$T -I$T/gcn/include -I$T/gcn -include algorithm -include bit -include cstring -include span"
cat > "$work/Makefile" <<'M'
SRC=$(shell find $(G)/shadps4/shader_recompiler $(G)/third_party/sirit/src -name '*.cpp') $(G)/shadps4/common/decoder.cpp $(G)/shadps4/common/path_util.cpp $(G)/shadps4/video_core/amdgpu/pixel_format.cpp
OBJ=$(patsubst $(G)/%.cpp,$(W)/o/%.o,$(SRC))
all: $(OBJ)
$(W)/o/%.o: $(G)/%.cpp
	@mkdir -p $(dir $@)
	@g++-14 $(F) -MMD -c $< -o $@
-include $(OBJ:.o=.d)
M
make -s -j"$(nproc)" -f "$work/Makefile"
gcc -c "$here/stub.c" -o "$work/stub.o"
g++-14 $F -c "$here/corpus.cpp" -o "$work/corpus.o"
g++-14 -rdynamic "$work/corpus.o" "$work/stub.o" $(find "$work/o" -name '*.o') -lfmt -lZydis -lZycore -ldl -o "$work/corpus"
rm -rf "$work/spv"; mkdir "$work/spv"
# FMT32: bit n = colour target n uses the 32-bit export format, else FP16. The real one is draw state.
for mask in 0 255 2; do FMT32=$mask "$work/corpus" f "$bins" "$work/spv" > "$work/result-$mask.txt" || true; done
bad=0; : > "$work/invalid.txt"
for f in "$work"/spv/*.spv; do
    spirv-val --target-env vulkan1.3 --uniform-buffer-standard-layout --scalar-block-layout "$f" > "$work/val.txt" 2>&1 || { bad=$((bad+1)); echo "$(basename "$f"): $(head -1 "$work/val.txt")" >> "$work/invalid.txt"; }
done
total=$(find "$bins" -name '*.bin' | wc -l); ok=$(find "$work/spv" -name '*.spv' | wc -l)
echo "guest shaders: $total; translated: $ok; not translated: $((total-ok)); invalid SPIR-V: $bad"
for f in "$bins"/*.bin; do n=$(basename "$f" .bin); [ -f "$work/spv/$n.spv" ] || echo "not translated: $n"; done
cat "$work/invalid.txt"
