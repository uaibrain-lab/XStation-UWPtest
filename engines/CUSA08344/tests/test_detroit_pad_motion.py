# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the production Detroit UWP virtual IMU and touch gesture state."""
import os
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "src" / "runtime_pad.c").read_text()
def section(first, last):
    return source[source.index(first):source.index(last)]

# Use the real guest layouts, virtual motion algorithm, handle validation and
# motion exports; only the host reports and open session are synthetic.
layouts = section("#define ERR_INVALID_ARG", "static pthread_mutex_t lock")
motion = section("/* Detroit UWP: tap View", "static void sample_host")
handle = section("static int32_t pad_ok_handle_locked", "static ABI int32_t pad_close")
exports = section("static ABI int32_t pad_reset_orientation", "static ABI int32_t pad_set_lightbar")
touch = section("static void touch_ids", "static void sample(PadData")
includes = r'''
#define ABI
#include <assert.h>
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static int opened=1,latest_report_valid=1;
'''
fixture = r'''
static PadData report(uint64_t us,uint32_t buttons,uint8_t rx,uint8_t ry){
    PadData d={.timestamp=us,.buttons=buttons,.right_x=rx,.right_y=ry,
              .left_x=128,.left_y=128,.connected=1,.orientation={0,0,0,1}};
    detroit_uwp_motion(&d);
    touch_ids(&d);
    float norm=0.f;
    for(int i=0;i<4;++i) norm+=d.orientation[i]*d.orientation[i];
    assert(fabsf(norm-1.f)<0.0001f);
    return d;
}
static void no_touch(PadData d){
    if(d.buttons & BTN_TOUCHPAD || d.touch_count)
        fprintf(stderr,"unexpected touch: buttons=0x%x count=%u\n",d.buttons,d.touch_count);
    assert(!(d.buttons & BTN_TOUCHPAD) && d.touch_count==0);
}
static void click(PadData d){
    if(!(d.buttons & BTN_TOUCHPAD) || d.touch_count!=1)
        fprintf(stderr,"missing touch: buttons=0x%x count=%u\n",d.buttons,d.touch_count);
    assert((d.buttons & BTN_TOUCHPAD) && d.touch_count==1);
    assert(d.touches[0].x==960 && d.touches[0].y==471 && d.touches[0].id);
}
static void idle(uint64_t us){no_touch(report(us,0,128,128));}
static void ordinary(void){
    idle(100000);
    no_touch(report(104000,BTN_TOUCHPAD,128,128));
    PadData a=report(108000,0,128,128);click(a);
    PadData b=report(112000,0,128,128);click(b);
    assert(b.touches[0].id==a.touches[0].id && b.touch_held_time==4000);
    idle(188000);
    no_touch(report(192000,BTN_TOUCHPAD,128,128));
    b=report(196000,0,128,128);click(b);
    assert(b.touches[0].id!=a.touches[0].id);
    idle(276000);
    a=report(280000,BTN_TOUCHPAD|BTN_R1|BTN_CROSS,255,0);
    assert(a.touch_count==1 && a.touches[0].x==1919 && a.touches[0].y==0);
    assert(a.buttons==BTN_CROSS && a.right_x==128 && a.right_y==128);
    b=report(284000,BTN_TOUCHPAD|BTN_R1,0,255);
    assert(b.touch_count==1 && b.touches[0].y==942 && b.touches[0].x==0);
    assert(b.touches[0].id==a.touches[0].id);
    idle(288000);
}
static void reset_tilt(void){
    idle(100000);
    PadData d=report(104000,BTN_TOUCHPAD,255,128);
    no_touch(d);
    assert(fabsf(d.orientation[1])>0.01f && fabsf(d.angular_velocity[1])>1.f);
    assert(d.right_x==128);
    assert(pad_reset_orientation(PAD_HANDLE)==0 && !latest_report_valid);
    d=report(108000,BTN_TOUCHPAD,128,128);
    no_touch(d);
    assert(d.orientation[3]==1.f && d.angular_velocity[1]==0.f);
    idle(112000);
    idle(116000);
    no_touch(report(120000,BTN_TOUCHPAD,128,128));
    click(report(124000,0,128,128));
}
static void toggle_linear(void){
    idle(100000);
    PadData d=report(104000,BTN_TOUCHPAD|BTN_L1,255,128);
    no_touch(d);
    assert(d.acceleration[0]>2.f && !(d.buttons & BTN_L1));
    assert(pad_motion_state(PAD_HANDLE,0)==0 && !latest_report_valid);
    d=report(108000,BTN_TOUCHPAD,128,128);
    assert(d.acceleration[0]==0.f && d.acceleration[2]==0.f);
    no_touch(d);idle(112000);
    assert(pad_motion_state(PAD_HANDLE,1)==0);
    d=report(116000,0,128,128);no_touch(d);
    assert(d.acceleration[2]==1.f);
    no_touch(report(120000,BTN_TOUCHPAD,128,128));
    click(report(124000,0,128,128));
}
static void reset_tap(void){
    idle(100000);
    no_touch(report(104000,BTN_TOUCHPAD,128,128));
    assert(pad_reset_orientation(PAD_HANDLE)==0);
    click(report(108000,0,128,128));
    idle(188000);
}
static void toggle_pulse(void){
    idle(100000);
    no_touch(report(104000,BTN_TOUCHPAD,128,128));
    PadData a=report(108000,0,128,128);click(a);
    assert(pad_motion_state(PAD_HANDLE,0)==0);
    PadData b=report(112000,0,128,128);click(b);
    assert(b.touches[0].id==a.touches[0].id && b.touch_held_time==4000);
    assert(b.acceleration[2]==0.f);
    idle(188000);
}
static void gap(int reverse){
    idle(100000);
    no_touch(report(104000,BTN_TOUCHPAD,255,128));
    uint64_t t=reverse?50000:400000;
    no_touch(report(t,BTN_TOUCHPAD,128,128));
    idle(t+4000);
    no_touch(report(t+8000,BTN_TOUCHPAD,128,128));
    click(report(t+12000,0,128,128));
}
int main(int argc,char **argv){
    assert(argc==2 && !hold_after_capture);
    switch(atoi(argv[1])){
    case 0:ordinary();break;
    case 1:reset_tilt();break;
    case 2:toggle_linear();break;
    case 3:reset_tap();break;
    case 4:toggle_pulse();break;
    case 5:gap(0);break;
    case 6:gap(1);break;
    default:abort();
    }
    return 0;
}
'''
names = ["tap/swipe normally", "orientation reset during tilt", "sensor disable during linear gesture",
         "orientation reset during real tap", "sensor disable during click pulse",
         "held View over sample gap", "held View over clock reversal"]
with tempfile.TemporaryDirectory() as tmp:
    c, exe = Path(tmp) / "motion.c", Path(tmp) / "motion"
    c.write_text(includes + layouts + motion + handle + exports + touch + fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-pthread", str(c), "-lm", "-o", str(exe)], check=True)
    failures = []
    for i, name in enumerate(names):
        result = subprocess.run([str(exe), str(i)], capture_output=True, text=True, timeout=10)
        print(f"{name}: {'PASS' if result.returncode == 0 else 'FAIL'}")
        if result.returncode:
            print(result.stderr)
            failures.append(name)
    if failures:
        raise SystemExit("regressions: " + ", ".join(failures))
