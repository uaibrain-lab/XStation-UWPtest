#!/usr/bin/env python3
"""Dozen (Detroit overlay): a graphics PSO never declares trailing render targets of unknown format."""
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = (root / 'graphics/mesa/titles/CUSA08344/src/microsoft/vulkan/dzn_pipeline.c').read_text()
i = src.index('while (color_count > 0 && color_fmts[color_count - 1] == VK_FORMAT_UNDEFINED)')
assert src.index('VkFormat color_fmts[MAX_RTS] = { 0 };') < src.index('color_count = ri->colorAttachmentCount;') < i
assert i < src.index('rts->NumRenderTargets = color_count;')
# Model of the translation, on the console's failing case and others.
def rt(colors):
    n = len(colors)
    while n and colors[n - 1] is None:
        n -= 1
    return n
assert rt([None]) == 0                      # depth-only pass recorded with one undefined colour attachment
assert rt(['R8G8B8A8', None]) == 1
assert rt([None, 'R16G16B16A16F']) == 2     # a gap stays a gap (slot 0 unknown, slot 1 used)
assert rt([]) == 0
print('PASS: Dozen render-target formats (trailing undefined slots dropped)')
