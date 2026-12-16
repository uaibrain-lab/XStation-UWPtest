#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual Detroit queue/advance functions with a fake SDL sink.
Run: python3 engines/CUSA08344/tests/test_audio3d.py [runtime_detroit.c]
Requires a native C compiler and pthreads (Linux/CLANG64).
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'src/runtime_detroit.c'
s = source.read_text(encoding='utf-8')

def section(begin, end):
    return s[s.index(begin):s.index(end, s.index(begin))]

preamble = r'''
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <pthread.h>
#include <assert.h>
#define ABI
static uint64_t ticks = 100000;
static uint64_t now_ns(void) { return ticks; }
typedef struct { int fail, backlog, calls; float last[4]; } SDL_AudioStream;
static int SDL_GetAudioStreamQueued(SDL_AudioStream *s) { return s->backlog; }
static int SDL_PutAudioStreamData(SDL_AudioStream *s, const void *buf, int bytes) {
    ++s->calls;
    if (s->fail) return 0;
    assert(bytes == sizeof(s->last));
    memcpy(s->last, buf, bytes);
    return 1;
}
static const char *SDL_GetError(void) { return "injected failure"; }
'''
body = r'''
int main(void) {
    A3dPort *p = &a3d_ports[0];
    A3dObject o = {.id=1,.retired=1,.gain=0.5f};
    float mix[4];
    SDL_AudioStream sink = {.fail=1};
    p->open=1; p->granularity=2; p->depth=2; p->max_objects=1;
    p->period_ns=100; p->drained_at=ticks; p->objects=&o; p->mix=mix; p->stream=&sink;
    const float bed[]={0.25f,0.5f,0.75f,1.f};
    const int16_t pcm[]={16384,-16384};
    assert(a3d_enqueue(p,&p->bed,0,2,1,bed,2)==0);
    assert(a3d_enqueue(p,&o.pcm,0,1,0,pcm,2)==0);
    assert(a3d_port_advance(0)==A3D_OUT_OF_RESOURCES);
    assert(p->bed.count==1 && o.pcm.count==1 && o.id==1 && p->queued==0);
    sink.fail=0;
    sink.backlog=1000;
    assert(a3d_port_advance(0)==A3D_NOT_READY && sink.calls==1);
    assert(p->bed.count==1 && o.pcm.count==1);
    sink.backlog=0;
    assert(a3d_port_advance(0)==0);
    assert(p->bed.count==0 && !p->bed.head && !p->bed.tail);
    assert(o.id==0 && !o.pcm.head && !o.pcm.tail && p->queued==1);
    assert(sink.last[0]==0.5f && sink.last[1]==0.75f && sink.last[2]==0.5f && sink.last[3]==0.75f);
    assert(a3d_port_advance(0)==0 && p->queued==2);
    assert(a3d_port_advance(0)==A3D_NOT_READY && sink.calls==3);
    ticks+=p->period_ns;
    assert(a3d_port_advance(0)==0 && p->queued==2);
    ticks+=2*p->period_ns;
    p->stream=NULL;
    assert(a3d_enqueue(p,&p->bed,0,2,1,bed,2)==0);
    assert(a3d_port_advance(0)==0 && p->bed.count==0 && p->queued==1);
    assert(a3d_port_advance(99)==A3D_INVALID_PORT);
    puts("PASS: failed submit preserves PCM/retired object; retry, downmix, backpressure, pacing, headless");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / 'audio.c'
    exe = Path(tmp) / ('audio.exe' if os.name == 'nt' else 'audio')
    c.write_text(preamble + section('#define A3D_INVALID_PORT', 'static void a3d_release(') + section('static ABI int32_t a3d_port_advance(', 'static int32_t a3d_wait(') + body, encoding='utf-8')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-pthread', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
