#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Offline DXIL check for the Detroit Dozen compiler overlay (no D3D12 device).
# Builds spirv2dxil natively from pinned Mesa + common + titles/CUSA08344, translates
# test shaders at SM 6.5/6.6, then disassembles and validates with Microsoft's DXC.
# Needs: meson ninja bison flex python3-mako/packaging/yaml glslang-tools, DXC_DIR.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
meson=${MESON:-meson}
work=${XSTATION_DXIL_WORK:-"$root/out/dxil"}
dxc_dir=${DXC_DIR:?DXC_DIR must point at an extracted DXC Linux release}
cache="$root/out/downloads"
archive="$cache/mesa-26.2.4.tar.xz"
mkdir -p "$cache" "$work"
if [[ ! -f "$archive" ]]; then
    curl --fail --location --retry 3 'https://archive.mesa3d.org/mesa-26.2.4.tar.xz' -o "$archive.part"
    mv -- "$archive.part" "$archive"
fi
printf '%s  %s\n' 'bce5f7fbebb934373b86c999a064d52fb5065878dc57f287f95346648ec832e9' "$archive" | sha256sum --check --status
if [[ ! -d "$work/source" ]]; then
    mkdir "$work/source"
    tar -xJf "$archive" -C "$work/source" --strip-components=1
fi
python3 "$root/graphics/mesa/sync-source.py" "$work/source" \
    "$root/graphics/mesa/common" "$root/graphics/mesa/titles/CUSA08344"
# Test harness only: with no GL/Vulkan API enabled Mesa 26.2.4 builds libnir.a from nir_stub.c
# (src/compiler/nir/meson.build: with_nir_headers_only = not with_gfx_compute or ...). spirv2dxil
# needs the real NIR, so this work copy forces it. Driver builds (build-mesa.sh) are untouched.
nir_meson="$work/source/src/compiler/nir/meson.build"
if ! grep -q '^with_nir_headers_only = false and ($' "$nir_meson"; then
    sed -i 's/^with_nir_headers_only = not with_gfx_compute or ($/with_nir_headers_only = false and (/' "$nir_meson"
fi
grep -q '^with_nir_headers_only = false and ($' "$nir_meson"
setup_args=()
if [[ -f "$work/build/build.ninja" ]]; then setup_args+=(--reconfigure); fi
"$meson" setup "${setup_args[@]}" "$work/build" "$work/source" --buildtype=debugoptimized \
    -Dplatforms= -Dvulkan-drivers= -Dgallium-drivers= -Dopengl=false -Dgles1=disabled \
    -Dgles2=disabled -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dllvm=disabled \
    -Dspirv-to-dxil=true -Dmicrosoft-clc=disabled -Dshader-cache=disabled -Dvideo-codecs= \
    -Dbuild-tests=false -Dtools= -Dspirv-tools=disabled -Dxmlconfig=disabled
s2d="$work/build/src/microsoft/spirv_to_dxil/spirv2dxil"
# Option letters of this Mesa's spirv2dxil (it has no --help).
grep -n -A6 "case 'm':\|case 'x':\|parse_shader_model\|parse_validator" "$work/source/src/microsoft/spirv_to_dxil/spirv2dxil.c" || true
if ! ninja -C "$work/build" src/microsoft/spirv_to_dxil/spirv2dxil; then
    # Mesa 26.2.4 on Linux: the generated link line misses the NIR core objects. Report where
    # they are, then link the same object against every static library the build produced.
    echo "spirv2dxil link failed; locating NIR core symbols"
    nir_a="$work/build/src/compiler/nir/libnir.a"
    ls -l "$nir_a" || true
    head -c 8 "$nir_a" | od -c | head -1 || true   # "!<thin>" marks a thin archive
    ar t "$nir_a" | wc -l || true
    ar t "$nir_a" | grep -E '/nir(_builder|_validate)?\.c\.o$' || echo "nir.c/nir_builder.c objects not in libnir.a"
    find "$work/build" -name 'nir_builder.c.o' -o -name 'nir.c.o' | head
    grep -n "nir_builder.c\|'nir.c'\|libnir\b\|_libnir\|idep_nir\b" "$work/source/src/compiler/nir/meson.build" | head -30
    find "$work/build" -name '*.a' -print0 | xargs -0 -n1 sh -c 'nm -A --defined-only "$0" 2>&1' |
        grep -E '(T|t) (nir_builder_instr_insert|nir_validate_shader)$' || echo "not in any archive"
    ninja -C "$work/build" -t targets all | grep -E '\.a:' | cut -d: -f1 | sort -u > "$work/archives.txt"
    ninja -C "$work/build" $(cat "$work/archives.txt") >/dev/null
    mapfile -t archives < <(sed "s|^|$work/build/|" "$work/archives.txt")
    c++ -o "$s2d" "$work/build/src/microsoft/spirv_to_dxil/spirv2dxil.p/spirv2dxil.c.o" \
        -Wl,--start-group "${archives[@]}" -Wl,--end-group -lz -lzstd -lm -pthread
fi

export LD_LIBRARY_PATH="$dxc_dir/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
dxc="$dxc_dir/bin/dxc"
dxv="$dxc_dir/bin/dxv"
ls -l "$dxc_dir/bin" "$dxc_dir/lib"
shaders="$root/engines/CUSA08344/tests/dxil"
out="$work/out"; mkdir -p "$out"
fail=0
translate() { # name sm expect(ok|reject)
    local name=$1 sm=$2 expect=$3 base="$out/$1-sm$2"
    glslangValidator -V --target-env vulkan1.2 "$shaders/$name.comp" -o "$base.spv" >/dev/null
    if "$s2d" -s compute -e main -m "$sm" -x 1.8 -o "$base.dxil" "$base.spv" >"$base.log" 2>&1 &&
       [[ -s "$base.dxil" ]]; then
        if [[ $expect == reject ]]; then echo "FAIL: $name SM$sm was accepted"; fail=1; return; fi
    else
        echo "--- spirv2dxil $name SM$sm (no DXIL written) ---"
        cat "$base.log"
        if [[ $expect == reject ]]; then echo "PASS: $name SM$sm rejected cleanly"; return; fi
        echo "FAIL: $name SM$sm translation failed"; fail=1; return
    fi
    "$dxc" -dumpbin "$base.dxil" > "$base.ll"
    if [[ -x "$dxv" ]]; then
        if "$dxv" "$base.dxil" >"$base.val" 2>&1; then echo "PASS: $name SM$sm validated by dxv"
        else cat "$base.val"; echo "FAIL: $name SM$sm DXIL validation"; fail=1; fi
    else
        echo "FAIL: no dxv in DXC release"; fail=1
    fi
}
translate atomic32_ssbo 6.5 ok
translate atomic32_ssbo 6.6 ok
translate atomic64_ssbo 6.6 ok
translate atomic64_ssbo 6.5 reject
ll="$out/atomic64_ssbo-sm6.6.ll"
if [[ -f $ll ]]; then
    grep -E 'call i64 @dx\.op\.atomicBinOp\.i64' "$ll" | head -3
    grep -E 'call i64 @dx\.op\.atomicCompareExchange\.i64' "$ll" | head -3
    n=$(grep -cE 'call i64 @dx\.op\.atomic(BinOp|CompareExchange)\.i64' "$ll" || true)
    [[ $n -ge 9 ]] || { echo "FAIL: expected >= 9 i64 atomic calls, got $n"; fail=1; }
    grep -iE 'Int64|64-bit|atomic' "$ll" | grep -E '^;' | head -10
fi
ll32="$out/atomic32_ssbo-sm6.6.ll"
if [[ -f $ll32 ]] && grep -q 'atomicBinOp.i64\|atomicCompareExchange.i64' "$ll32"; then
    echo "FAIL: 32-bit shader produced i64 atomics"; fail=1
fi
exit $fail
