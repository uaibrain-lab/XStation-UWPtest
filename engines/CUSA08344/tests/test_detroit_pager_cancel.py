# SPDX-License-Identifier: GPL-2.0-or-later
"""Check eviction cancellation and restoration at both lock boundaries."""
from pathlib import Path
s=(Path(__file__).resolve().parents[1]/'src/tlou194_uwp_memory.c').read_text()
ev=s[s.index('static void pager_evict('):s.index('/* Make room (2026-10-31')]
assert ev.index('if (e->pinned) { pager_restore') < ev.index('VirtualProtect(')
assert ev.index('int same=written && !e->pinned;') > ev.index('pager_slot_io(slot,copy,1)')
assert ev.index('int same=written && !e->pinned;') < ev.index('VirtualFree(')
assert 'if (e->state==PG_EVICTING &&' in ev
assert 'if (!left) pager_restore(chunk,e);' in ev
pin=s[s.index('static void pager_pin('):s.index('void runtime_memory_pager_pin(')]
assert 'if (e->state==PG_SWEPT || e->state==PG_EVICTING) pager_restore(chunk,e);' in pin
print('PASS: source guards for queued pins, in-flight pins and failed writes')
