# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise Detroit Audio3d's real exports with a deterministic clock and PCM sink."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
sdl = r'''
#ifndef AUDIO3D_TEST_SDL_H
#define AUDIO3D_TEST_SDL_H
#include <stdbool.h>
typedef struct SDL_AudioStream SDL_AudioStream;
typedef struct { int format, channels, freq; } SDL_AudioSpec;
#define SDL_AUDIO_F32 0x8120
#define SDL_INIT_AUDIO 0x10
#define SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK 0xffffffffu
bool SDL_InitSubSystem(unsigned flags);
SDL_AudioStream *SDL_OpenAudioDeviceStream(unsigned device,const SDL_AudioSpec *spec,void *cb,void *userdata);
bool SDL_ResumeAudioStreamDevice(SDL_AudioStream *stream);
void SDL_DestroyAudioStream(SDL_AudioStream *stream);
int SDL_GetAudioStreamQueued(SDL_AudioStream *stream);
bool SDL_PutAudioStreamData(SDL_AudioStream *stream,const void *data,int size);
const char *SDL_GetError(void);
#endif
'''
fixture = r'''
#define _GNU_SOURCE
#include "runtime.h"
#include <SDL3/SDL.h>
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define INVALID_PORT ((int32_t)0x80EA0002)
#define INVALID_PARAMETER ((int32_t)0x80EA0004)
#define NOT_READY ((int32_t)0x80EA0007)
#define OUT_OF_RESOURCES ((int32_t)0x80EA0006)
#define FRAMES 48
#define BYTES (FRAMES*2*sizeof(float))

/* The runtime's clock alone is virtual. Gate its first sleep to reproduce
   close/reopen before the blocked call can reacquire the port mutex. */
static _Atomic uint64_t virtual_ns=1000000000;
static _Atomic unsigned sleeps;
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed=PTHREAD_COND_INITIALIZER;
static int armed,entered,released;
int __wrap_clock_gettime(clockid_t clock,struct timespec *ts) {
    assert(clock==CLOCK_MONOTONIC);
    uint64_t ns=atomic_load(&virtual_ns);
    ts->tv_sec=(time_t)(ns/1000000000u);ts->tv_nsec=(long)(ns%1000000000u);
    return 0;
}
int __wrap_nanosleep(const struct timespec *ts,struct timespec *remainder) {
    (void)remainder;atomic_fetch_add(&sleeps,1);
    pthread_mutex_lock(&gate);
    if(armed){
        armed=0;entered=1;pthread_cond_broadcast(&changed);
        while(!released)pthread_cond_wait(&changed,&gate);
        pthread_mutex_unlock(&gate);
        /* Interrupted before any virtual time elapsed. */
        errno=EINTR;return -1;
    }
    pthread_mutex_unlock(&gate);
    atomic_fetch_add(&virtual_ns,(uint64_t)ts->tv_sec*1000000000u+(uint64_t)ts->tv_nsec);
    return 0;
}

/* Minimal SDL boundary: accepted, rejected, or backpressured submission.
   Input is produced by the runtime's real bed/object mixer. */
struct SDL_AudioStream { unsigned serial; };
static unsigned created,destroyed,submissions;
static int queued_bytes,fail_submit,fail_resume;
static float last_pcm[FRAMES*2];
bool SDL_InitSubSystem(unsigned flags){assert(flags==SDL_INIT_AUDIO);return true;}
SDL_AudioStream *SDL_OpenAudioDeviceStream(unsigned device,const SDL_AudioSpec *spec,void *cb,void *userdata){
    assert(device==SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK && !cb && !userdata);
    assert(spec->format==SDL_AUDIO_F32 && spec->channels==2 && spec->freq==48000);
    SDL_AudioStream *s=malloc(sizeof(*s));assert(s);s->serial=++created;return s;
}
bool SDL_ResumeAudioStreamDevice(SDL_AudioStream *s){assert(s);return !fail_resume;}
void SDL_DestroyAudioStream(SDL_AudioStream *s){assert(s);++destroyed;free(s);}
int SDL_GetAudioStreamQueued(SDL_AudioStream *s){assert(s);return queued_bytes;}
bool SDL_PutAudioStreamData(SDL_AudioStream *s,const void *data,int size){
    assert(s && size==(int)BYTES);
    if(fail_submit)return false;
    memcpy(last_pcm,data,BYTES);++submissions;return true;
}
const char *SDL_GetError(void){return "injected SDL error";}
/* Fail a specific host allocation, leaving earlier allocations successful. */
static int calloc_fail_after=-1;
static void *live_allocs[64];
void *__real_calloc(size_t count,size_t size);
void __real_free(void *p);
void *__wrap_calloc(size_t count,size_t size){
    if(calloc_fail_after==0){calloc_fail_after=-1;return NULL;}
    if(calloc_fail_after>0)--calloc_fail_after;
    void *p=__real_calloc(count,size);
    if(p){
        unsigned i=0;
        while(i<64&&live_allocs[i])++i;
        assert(i<64);live_allocs[i]=p;
    }
    return p;
}
void __wrap_free(void *p){
    if(p)for(unsigned i=0;i<64;++i)if(live_allocs[i]==p){live_allocs[i]=NULL;break;}
    __real_free(p);
}
static int32_t guest_errno;
int32_t *runtime_errno(void){return &guest_errno;}
uintptr_t runtime_lookup(const RuntimeExport *t,size_t n,const char *name){
    for(size_t i=0;i<n;++i)if(!strcmp(t[i].name,name))return (uintptr_t)t[i].function;
    return 0;
}

/* Drive guest-visible exports; no access to production static port state. */
typedef struct {
    uint64_t size_this;
    uint32_t granularity,rate,max_objects,queue_depth,buffer_mode,pad,num_beds;
} OpenParams;
typedef int32_t (ABI *Initialize)(int64_t);
typedef int32_t (ABI *Terminate)(void);
typedef int32_t (ABI *Open)(int32_t,const OpenParams*,uint32_t*);
typedef int32_t (ABI *Port)(uint32_t);
typedef int32_t (ABI *Push)(uint32_t,uint32_t);
typedef int32_t (ABI *Bed)(uint32_t,uint32_t,uint32_t,const void*,uint32_t);
typedef int32_t (ABI *Level)(uint32_t,uint32_t*,uint32_t*);
typedef struct { uint32_t format,pad; const void *buffer; uint32_t samples,pad2; } Pcm;
typedef struct { uint32_t id,pad; const void *value; uint64_t size; } Attr;
typedef int32_t (ABI *Reserve)(uint32_t,uint32_t*);
typedef int32_t (ABI *SetAttrs)(uint32_t,uint32_t,uint64_t,const Attr*);
static Reserve reserve;
static SetAttrs set_attrs;
static Initialize init;
static Terminate term;
static Open open_port;
static Port close_port,advance,flush;
static Push push;
static Bed bed;
static Level level;
static const OpenParams params={.size_this=sizeof(OpenParams),.granularity=FRAMES,.max_objects=2,.queue_depth=2};
static uint32_t open_valid(void){
    uint32_t id=UINT32_MAX;assert(!open_port(0xff,&params,&id));assert(id<4);return id;
}
static void expect_level(uint32_t id,uint32_t count){
    uint32_t q=99,free_slots=99;assert(!level(id,&q,&free_slots));
    fprintf(stderr,"port %u level=%u expected=%u\n",id,q,count);
    assert(q==count&&free_slots==2-count);
}
static int32_t write_pcm(uint32_t id,float left,float right){
    float pcm[FRAMES*2];
    for(unsigned i=0;i<FRAMES;++i){pcm[2*i]=left;pcm[2*i+1]=right;}
    return bed(id,2,1,pcm,FRAMES);
}
static void expect_pcm(float left,float right){
    for(unsigned i=0;i<FRAMES;++i){assert(last_pcm[2*i]==left);assert(last_pcm[2*i+1]==right);}
}
static void ordinary(void){
    uint32_t id=open_valid();
    assert(!write_pcm(id,.25f,-.25f));assert(!write_pcm(id,.5f,-.5f));
    assert(write_pcm(id,.75f,-.75f)==NOT_READY);
    unsigned before=submissions;
    queued_bytes=(int)BYTES*5;assert(advance(id)==NOT_READY);
    queued_bytes=-1;assert(advance(id)==OUT_OF_RESOURCES);
    queued_bytes=0;fail_submit=1;assert(advance(id)==OUT_OF_RESOURCES);fail_submit=0;
    assert(submissions==before);expect_level(id,0);
    assert(!advance(id));expect_pcm(.25f,-.25f);
    assert(!advance(id));expect_pcm(.5f,-.5f);
    assert(submissions==before+2);expect_level(id,2);
    assert(advance(id)==NOT_READY);assert(!push(id,0));expect_level(id,2);
    assert(!push(id,1));expect_level(id,1);
    assert(!flush(id));expect_level(id,0);
    assert(!close_port(id));assert(flush(id)==INVALID_PORT);
}


static void make_pcm(Pcm *pcm,float *samples,float value){
    for(unsigned i=0;i<FRAMES;++i)samples[i]=value;
    *pcm=(Pcm){.format=1,.buffer=samples,.samples=FRAMES};
}
static uint32_t object_valid(uint32_t id){
    uint32_t object=UINT32_MAX;assert(!reserve(id,&object));assert(object&&object!=UINT32_MAX);
    return object;
}
static void play_object(uint32_t id,float expected){
    assert(!advance(id));
    fprintf(stderr,"object PCM=%g expected=%g\n",last_pcm[0],expected);
    expect_pcm(expected,expected);
    assert(!flush(id));
}
static void batch_backpressure(void){
    uint32_t id=open_valid(),object=object_valid(id);
    float a[FRAMES],b[FRAMES],c[FRAMES],gain=1.f;
    Pcm pa,pb,pc;make_pcm(&pa,a,.25f);make_pcm(&pb,b,.5f);make_pcm(&pc,c,.75f);
    Attr first[]={{.id=5,.value=&gain,.size=sizeof(gain)},{.id=1,.value=&pa,.size=sizeof(pa)}};
    Attr batch[]={{.id=1,.value=&pb,.size=sizeof(pb)},{.id=1,.value=&pc,.size=sizeof(pc)}};
    assert(!set_attrs(id,object,2,first));
    assert(set_attrs(id,object,2,batch)==NOT_READY);
    play_object(id,.25f);
    int32_t retry=set_attrs(id,object,2,batch);
    fprintf(stderr,"batch retry after one quantum: result=0x%08x expected=0\n",(unsigned)retry);
    assert(!retry);
    play_object(id,.5f);play_object(id,.75f);play_object(id,0.f);
    assert(!close_port(id));
}
static void batch_reset(void){
    uint32_t id=open_valid(),object=object_valid(id);
    float a[FRAMES],b[FRAMES],c[FRAMES],gain=1.f,half=.5f;
    Pcm pa,pb,pc;make_pcm(&pa,a,.25f);make_pcm(&pb,b,.5f);make_pcm(&pc,c,.75f);
    Attr first[]={{.id=5,.value=&gain,.size=sizeof(gain)},{.id=1,.value=&pa,.size=sizeof(pa)}};
    assert(!set_attrs(id,object,2,first));
    Attr broken[]={{.id=7},{.id=1,.value=&pb,.size=sizeof(pb)},{.id=5,.value=&gain,.size=0}};
    assert(set_attrs(id,object,3,broken)==INVALID_PARAMETER);
    play_object(id,.25f);play_object(id,0.f);
    /* A successful reset still discards old queued frames and applies gain
       before rendering, even when the reset attribute is last in the batch. */
    assert(!set_attrs(id,object,2,first));
    Attr replace[]={{.id=1,.value=&pc,.size=sizeof(pc)},{.id=5,.value=&half,.size=sizeof(half)},{.id=7}};
    assert(!set_attrs(id,object,3,replace));
    play_object(id,.375f);play_object(id,0.f);
    assert(!close_port(id));
}
static void batch_allocation(void){
    uint32_t id=open_valid(),object=object_valid(id);
    float b[FRAMES],c[FRAMES],gain=1.f,half=.5f;
    Pcm pb,pc;make_pcm(&pb,b,.5f);make_pcm(&pc,c,.75f);
    Attr initial={.id=5,.value=&gain,.size=sizeof(gain)};
    Attr batch[]={{.id=5,.value=&half,.size=sizeof(half)},
                  {.id=1,.value=&pb,.size=sizeof(pb)},{.id=1,.value=&pc,.size=sizeof(pc)}};
    assert(!set_attrs(id,object,1,&initial));
    calloc_fail_after=1;
    assert(set_attrs(id,object,3,batch)==OUT_OF_RESOURCES);
    play_object(id,0.f);
    /* Gain remains unchanged when a later allocation fails. */
    Attr frame={.id=1,.value=&pb,.size=sizeof(pb)};
    assert(!set_attrs(id,object,1,&frame));play_object(id,.5f);
    assert(!set_attrs(id,object,3,batch));
    play_object(id,.25f);play_object(id,.375f);play_object(id,0.f);
    assert(!close_port(id));
}

typedef struct { uint32_t id; int blocking_push; int32_t result; } Waiter;
static void *wait_thread(void *arg){
    Waiter *w=arg;
    w->result=w->blocking_push?push(w->id,1):flush(w->id);return NULL;
}
static void recycle(int blocking_push,int terminate,int new_frames){
    uint32_t id=open_valid();
    assert(!write_pcm(id,.25f,-.25f)&&!advance(id));
    assert(!write_pcm(id,.5f,-.5f)&&!advance(id));expect_level(id,2);
    pthread_mutex_lock(&gate);armed=1;entered=released=0;pthread_mutex_unlock(&gate);
    Waiter waiter={.id=id,.blocking_push=blocking_push,.result=123};
    pthread_t thread;unsigned before_sleep=atomic_load(&sleeps);
    assert(!pthread_create(&thread,NULL,wait_thread,&waiter));
    pthread_mutex_lock(&gate);
    while(!entered)pthread_cond_wait(&changed,&gate);
    pthread_mutex_unlock(&gate);

    if(terminate){assert(!term());assert(!init(0));}
    else assert(!close_port(id));
    uint32_t new_id=open_valid();assert(new_id==id);
    for(int i=0;i<new_frames;++i){assert(!write_pcm(new_id,.75f,-.75f));assert(!advance(new_id));}
    expect_level(new_id,(uint32_t)new_frames);
    unsigned new_submissions=submissions;
    pthread_mutex_lock(&gate);released=1;pthread_cond_broadcast(&changed);pthread_mutex_unlock(&gate);
    assert(!pthread_join(thread,NULL));
    fprintf(stderr,"%s across %s/reopen: old result=0x%08x expected=0x%08x, sleep calls=%u\n",
            blocking_push?"blocking push":"flush",terminate?"terminate":"close",
            (unsigned)waiter.result,(unsigned)INVALID_PORT,atomic_load(&sleeps)-before_sleep);
    assert(waiter.result==INVALID_PORT);
    assert(atomic_load(&sleeps)==before_sleep+1);
    assert(submissions==new_submissions);expect_level(new_id,(uint32_t)new_frames);
    assert(!flush(new_id));expect_level(new_id,0);
    assert(!close_port(new_id));
}
int main(int argc,char **argv){
    alarm(8);unsetenv("BB_AUDIO");
#define RESOLVE(var,type,name) var=(type)runtime_detroit_resolve(name);assert(var)
    RESOLVE(init,Initialize,"sceAudio3dInitialize");
    RESOLVE(term,Terminate,"sceAudio3dTerminate");
    RESOLVE(open_port,Open,"sceAudio3dPortOpen");
    RESOLVE(close_port,Port,"sceAudio3dPortClose");
    RESOLVE(advance,Port,"sceAudio3dPortAdvance");
    RESOLVE(flush,Port,"sceAudio3dPortFlush");
    RESOLVE(push,Push,"sceAudio3dPortPush");
    RESOLVE(bed,Bed,"sceAudio3dBedWrite");
    RESOLVE(level,Level,"sceAudio3dPortGetQueueLevel");
    RESOLVE(reserve,Reserve,"sceAudio3dObjectReserve");
    RESOLVE(set_attrs,SetAttrs,"sceAudio3dObjectSetAttributes");
    assert(!init(0));
    if(argc==2 && !strcmp(argv[1],"flush"))recycle(0,0,0);
    else if(argc==2 && !strcmp(argv[1],"push"))recycle(1,1,2);
    else if(argc==2 && !strcmp(argv[1],"batch"))batch_backpressure();
    else if(argc==2 && !strcmp(argv[1],"reset"))batch_reset();
    else if(argc==2 && !strcmp(argv[1],"alloc"))batch_allocation();
    else {
        ordinary();
        batch_backpressure();batch_reset();batch_allocation();
        recycle(0,0,0);
        recycle(1,1,2);
        /* A failed backend open cannot publish a port or leak a stream. */
        fail_resume=1;uint32_t id=123;
        assert(open_port(0xff,&params,&id)==OUT_OF_RESOURCES&&id==UINT32_MAX);
        fail_resume=0;ordinary();
        setenv("BB_AUDIO","none",1);
        id=open_valid();assert(!write_pcm(id,.25f,-.25f)&&!advance(id));
        assert(!flush(id));expect_level(id,0);assert(!close_port(id));
        unsetenv("BB_AUDIO");
    }
    assert(!term());assert(created==destroyed);
    for(unsigned i=0;i<64;++i)assert(!live_allocs[i]);
    puts("PASS: Audio3d wait lifetime, new queue isolation, normal pacing, PCM retry/order, atomic object attribute batches and stream cleanup");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    (p / "SDL3").mkdir()
    (p / "SDL3/SDL.h").write_text(sdl)
    c, exe = p / "fixture.c", p / "audio3d_lifecycle"
    c.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(p), "-I", str(src), str(c),
                    str(src / "runtime_detroit.c"), "-Wl,--wrap=clock_gettime",
                    "-Wl,--wrap=nanosleep", "-Wl,--wrap=calloc", "-Wl,--wrap=free", "-o", str(exe)], check=True)
    subprocess.run([str(exe), *sys.argv[1:]], cwd=tmp, check=True, timeout=12)
