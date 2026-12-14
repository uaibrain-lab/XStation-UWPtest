# SPDX-License-Identifier: GPL-2.0-or-later
"""Native tests of Detroit's actual virtual IMU, touch and capture helpers."""
from pathlib import Path
import os
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / 'src/runtime_pad.c').read_text()
def part(start, end):
    return source[source.index(start):source.index(end, source.index(start))]

preamble = r'''
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <assert.h>
#include <stdio.h>
'''
body = r'''
static PadData frame(uint64_t t,uint32_t buttons,uint8_t x,uint8_t y) {
    PadData d={0};d.timestamp=t;d.connected=1;d.buttons=buttons;
    d.left_x=d.left_y=128;d.right_x=x;d.right_y=y;d.orientation[3]=1;
    return d;
}
int main(void) {
    PadData d=frame(100000,BTN_TOUCHPAD,128,128);
    detroit_uwp_motion(&d);assert(!d.touch_count && !d.buttons);
    d=frame(160000,0,128,128);detroit_uwp_motion(&d);touch_ids(&d);
    assert(d.touch_count==1 && (d.buttons&BTN_TOUCHPAD) && d.touches[0].id);
    uint8_t id=d.touches[0].id;
    d=frame(180000,0,128,128);detroit_uwp_motion(&d);touch_ids(&d);
    assert(d.touches[0].id==id && d.touch_held_time==20000);
    d=frame(260000,0,128,128);detroit_uwp_motion(&d);touch_ids(&d);
    assert(!d.touch_count);
    d=frame(270000,BTN_TOUCHPAD|BTN_R1,255,0);detroit_uwp_motion(&d);touch_ids(&d);
    assert(d.touch_count==1 && d.touches[0].x==1919 && d.touches[0].y==0);
    assert(d.right_x==128 && d.right_y==128 && !(d.buttons&(BTN_TOUCHPAD|BTN_R1)));
    assert(d.touches[0].id!=id);
    d=frame(280000,0,128,128);detroit_uwp_motion(&d);assert(!d.touch_count);
    d=frame(300000,BTN_TOUCHPAD,255,128);detroit_uwp_motion(&d);
    assert(d.right_x==128 && fabsf(d.angular_velocity[1])>0.1f);
    float norm=0;for(int i=0;i<4;i++)norm+=d.orientation[i]*d.orientation[i];
    assert(fabsf(norm-1.f)<0.0001f);
    d=frame(310000,BTN_TOUCHPAD|BTN_L1,255,128);detroit_uwp_motion(&d);
    assert(d.acceleration[0]>1.f && !(d.buttons&BTN_L1));
    d=frame(320000,BTN_CROSS,255,0);d.l2=180;d.touch_count=1;d.touches[0].id=2;
    assert(controls_active(&d));neutral_controls(&d);touch_ids(&d);
    assert(!controls_active(&d) && !d.touch_held_time && !d.touches[0].id);
    assert(d.orientation[3]==1.f && d.acceleration[2]==1.f);
    d=frame(330000,0,140,120);d.r2=10;assert(!controls_active(&d));
    d=frame(340000,0,128,128);d.r2=80;assert(controls_active(&d));
    d.connected=0;neutral_controls(&d);assert(d.acceleration[2]==0);
    puts("PASS: tap, swipe, touch identity, tilt, linear acceleration, capture neutralization");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    c=Path(tmp)/'pad.c'
    exe=Path(tmp)/'pad'
    c.write_text(preamble + part('enum {\n    BTN_L3=', 'typedef struct {\n    float pixel_density') + part('typedef struct {\n    uint64_t last_us,view_since', 'static void sample_host(') + part('static void neutral_controls(', '/* Touches as the DualShock') + part('static void touch_ids(', 'static void sample(PadData') + body)
    subprocess.run([os.environ.get('CC','cc'),'-std=c11',str(c),'-lm','-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
