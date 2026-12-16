# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile Detroit's actual pad exports and force close-before-lock interleavings."""
import os
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src" / "runtime_pad.c"
source = src.read_text()
# Keep the guest ABI layouts, constants and complete export implementations.
layouts = source[source.index("#define ERR_INVALID_ARG"):source.index("static pthread_mutex_t lock")]
exports = source[source.index("static ABI int32_t pad_init"):source.index("static const RuntimeExport exports[]")]
host = r'''
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static int initialized,opened,keyboard_watch_installed;
static size_t reads;
static uint8_t connected_count,lightbar[3]={0,0,255};
static _Atomic(unsigned) observed_keyboard_events;
static int detroit_motion_enabled,hold_after_capture,latest_report_valid;
static unsigned samples,resets,rumble_calls,led_calls,info_calls;
static uint8_t rumble_small,rumble_large;
typedef struct { int dummy; } SDL_Gamepad;
static SDL_Gamepad pad;
static bool keyboard_event_watch(void *unused, void *event){(void)unused;(void)event;return true;}
static bool SDL_AddEventWatch(bool (*cb)(void *,void *),void *data){assert(cb && !data);return true;}
static void detroit_motion_reset(void){++resets;}
static void detroit_motion_reset_orientation(void){++resets;}
static void detroit_rumble_set(uint8_t small,uint8_t large){++rumble_calls;rumble_small=small;rumble_large=large;}
static SDL_Gamepad *current_gamepad(void){++info_calls;return &pad;}
static int bbgpu_uwp_active(void){return 1;}
static void SDL_RumbleGamepad(SDL_Gamepad *g,uint16_t l,uint16_t r,unsigned ms){assert(g && ms);(void)l;(void)r;}
static void SDL_SetGamepadLED(SDL_Gamepad *g,uint8_t r,uint8_t b,uint8_t c){assert(g);(void)r;(void)b;(void)c;++led_calls;}
static uint64_t now_us(void){return 123;}
static void sample_report(PadData *d,uint64_t now){++samples;memset(d,0,sizeof(*d));d->connected=1;d->timestamp=now;}

/* Arrest just the worker's first attempt to acquire the production mutex.
   The main thread can close the pad before that attempt actually locks it. */
static sem_t entered,release_worker;
static _Thread_local int arrest;
int __real_pthread_mutex_lock(pthread_mutex_t *);
int __wrap_pthread_mutex_lock(pthread_mutex_t *m){
    if(m==&lock && arrest){
        arrest=0;
        assert(sem_post(&entered)==0);
        while(sem_wait(&release_worker)!=0)assert(errno==EINTR);
    }
    return __real_pthread_mutex_lock(m);
}
'''
fixture = r'''
enum { READ_STATE,READ,CLOSE,VIBRATION,INFO,LIGHTBAR };
struct Call { int which; int32_t result; PadData data[2]; ControllerInfo info; };
static void *worker(void *p){
    struct Call *c=p;
    uint8_t param[4]={31,63,95,0};
    arrest=1;
    switch(c->which){
    case READ_STATE:c->result=pad_read_state(PAD_HANDLE,c->data);break;
    case READ:c->result=pad_read(PAD_HANDLE,c->data,2);break;
    case CLOSE:c->result=pad_close(PAD_HANDLE);break;
    case VIBRATION:c->result=pad_vibration(PAD_HANDLE,param);break;
    case INFO:c->result=pad_info(PAD_HANDLE,&c->info);break;
    case LIGHTBAR:c->result=pad_set_lightbar(PAD_HANDLE,param);break;
    }
    return NULL;
}
static void open_pad(void){assert(pad_init()==0);assert(pad_open(1,0,0,NULL)==PAD_HANDLE);}
static void basic(void){
    assert(pad_open(1,0,0,NULL)==ERR_NOT_INITIALIZED);
    assert(pad_get_handle(1,0,0)==ERR_NOT_INITIALIZED);
    open_pad();
    assert(pad_open(1,0,0,NULL)==ERR_ALREADY_OPENED);
    assert(pad_get_handle(1,0,0)==PAD_HANDLE);
    PadData d[2];memset(d,0xa5,sizeof(d));
    PadData canary=d[1];
    assert(pad_read(PAD_HANDLE,d,0)==ERR_INVALID_ARG);
    assert(pad_read(PAD_HANDLE,NULL,1)==ERR_INVALID_ARG);
    assert(pad_read(PAD_HANDLE,d,65)==ERR_INVALID_ARG);
    assert(pad_read(PAD_HANDLE,d,2)==1 && samples==1 && d[0].timestamp==123);
    assert(memcmp(&d[1],&canary,sizeof(canary))==0);
    assert(pad_read_state(PAD_HANDLE,d)==0 && samples==2);
    assert(pad_motion_state(PAD_HANDLE,0)==0 && !detroit_motion_enabled);
    assert(pad_reset_orientation(PAD_HANDLE)==0);
    assert(pad_ok_handle_flag(PAD_HANDLE,1)==0);
    assert(pad_reset_lightbar(PAD_HANDLE)==0);
    assert(pad_close(PAD_HANDLE)==0);
    assert(pad_get_handle(1,0,0)==ERR_INVALID_HANDLE);
    assert(pad_motion_state(PAD_HANDLE,1)==ERR_INVALID_HANDLE);
    assert(pad_ok_handle_flag(PAD_HANDLE,1)==ERR_INVALID_HANDLE);
    assert(pad_read(PAD_HANDLE,NULL,0)==ERR_INVALID_HANDLE);
    assert(pad_reset_lightbar(PAD_HANDLE)==ERR_INVALID_HANDLE);
    assert(pad_open(1,0,0,NULL)==PAD_HANDLE && detroit_motion_enabled);
    assert(pad_read_state(PAD_HANDLE,d)==0 && samples==3);
    assert(pad_close(PAD_HANDLE)==0);
}
static void race(int which){
    open_pad();
    struct Call c={.which=which};memset(c.data,0xa5,sizeof(c.data));memset(&c.info,0xa5,sizeof(c.info));
    struct Call before=c;
    pthread_t thread;
    assert(sem_init(&entered,0,0)==0 && sem_init(&release_worker,0,0)==0);
    assert(pthread_create(&thread,NULL,worker,&c)==0);
    while(sem_wait(&entered)!=0)assert(errno==EINTR);
    assert(pad_close(PAD_HANDLE)==0);
    unsigned post_resets=resets,post_rumble=rumble_calls;
    assert(sem_post(&release_worker)==0);
    assert(pthread_join(thread,NULL)==0);
    assert(sem_destroy(&entered)==0 && sem_destroy(&release_worker)==0);
    assert(c.result==ERR_INVALID_HANDLE);
    assert(memcmp(c.data,before.data,sizeof(c.data))==0 && samples==0 && reads==0);
    assert(memcmp(&c.info,&before.info,sizeof(c.info))==0);
    assert(resets==post_resets && rumble_calls==post_rumble && !rumble_small && !rumble_large);
    assert(!led_calls && !info_calls && lightbar[0]==0 && lightbar[1]==0 && lightbar[2]==255);
}
int main(int argc,char **argv){
    assert(argc==2);
    if(strcmp(argv[1],"basic")==0)basic();else race(atoi(argv[1]));
    return 0;
}
'''
includes = r'''
#define ABI
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
'''
cases = ["basic", "0", "1", "2", "3", "4", "5"]
names = ["normal lifecycle", "state read", "buffered read", "duplicate close", "vibration", "controller info", "lightbar"]
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / "pad.c"
    exe = Path(tmp) / "pad"
    c.write_text(includes + layouts + host + exports + fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-pthread", str(c), "-Wl,--wrap=pthread_mutex_lock", "-o", str(exe)], check=True)
    failures = []
    for arg, name in zip(cases, names):
        result = subprocess.run([str(exe), arg], capture_output=True, text=True, timeout=10)
        print(f"{name}: {'PASS' if result.returncode == 0 else 'FAIL'}")
        if result.returncode:
            print(result.stderr)
            failures.append(name)
    if failures:
        raise SystemExit("regressions: " + ", ".join(failures))
