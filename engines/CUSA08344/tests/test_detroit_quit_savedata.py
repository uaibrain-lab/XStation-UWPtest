# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real quit state machine with fake SDL and mounted saves."""
from pathlib import Path
import os
import subprocess
import tempfile
import sys

source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'src/runtime_services.c'
src = source.read_text()
start = src.index('static int quit_pending, quit_waiting;')
end = src.index('/* ---- NetCtl', start) if '/* ---- NetCtl' in src else len(src)
pre = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#define ABI
#define SDL_EVENT_QUIT 256
typedef struct { int type; } SDL_Event;
static int mounted, events;
static int runtime_savedata_mounted(void) { return mounted; }
static int SDL_PushEvent(SDL_Event *e) { assert(e->type == SDL_EVENT_QUIT); ++events; return 1; }
static void note(const char *s) { (void)s; }
static int runtime_rebirth(void) { return 0; }
static int runtime_rebirth_free_level(int x) { return x; }
'''
body = r'''
static void reset(void) { mounted=events=quit_pending=quit_waiting=0; quit_armed=0; }
static void arm(void) { assert(!launch_browser("bb:p",0)); assert(launch_browser("bb:d",0)==1); }
int main(void) {
    reset(); mounted=1; runtime_quit_on_save_done(); assert(events==0);
    reset(); mounted=1; arm(); launch_browser("bb:t",0);
    assert(events==0 && quit_waiting && !quit_armed);
    launch_browser("bb:t",0); assert(events==0 && quit_waiting);
    runtime_quit_on_save_done(); assert(events==0);
    mounted=0; runtime_quit_on_save_done(); assert(events==1 && !quit_waiting);
    runtime_quit_on_save_done(); launch_browser("bb:t",0); assert(events==1);
    reset(); mounted=1; arm(); runtime_quit_on_open("/menu/logo_test");
    launch_browser("bb:t",0); assert(events==0 && quit_waiting);
    mounted=0; runtime_quit_on_save_done(); assert(events==1);
    reset(); arm(); launch_browser("bb:t",0); assert(events==1 && !quit_waiting && !quit_armed);
    reset(); arm(); quit_armed=time(NULL)-121; launch_browser("bb:t",0); assert(events==0);
    reset(); arm(); runtime_quit_on_open("/other"); assert(events==0 && quit_armed);
    runtime_quit_on_open("/menu/logo_test"); assert(events==1 && !quit_armed);
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    c, exe = p / 'quit.c', p / 'quit'
    c.write_text(pre + src[start:end] + body)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-pthread', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print('PASS: normal saves, deferred title quit, repeated title events, logo path, expiry and immediate safe exit')
