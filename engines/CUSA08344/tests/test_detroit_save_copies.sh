#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
set -eu
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd)
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
python3 - "$root/source/game_app.cpp" "$work/detroit_saves_extract.inc" <<'PY'
import sys
s = open(sys.argv[1]).read()
a = s.index('namespace DetroitSaves {'); b = s.index('} // namespace DetroitSaves', a)
open(sys.argv[2], 'w').write(s[a:b] + '}\n')
PY
${CXX:-g++} -std=c++20 -O1 -I"$work" "$here/test_detroit_save_copies.cpp" -o "$work/t"
"$work/t" "$work/fs"
