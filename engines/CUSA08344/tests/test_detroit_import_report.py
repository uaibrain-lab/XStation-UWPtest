# SPDX-License-Identifier: GPL-2.0-or-later
"""Native fixture: exercise real loader relocations and report generation, without game data."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
probe = (src / "probe.c").read_text()
detroit = (src / "runtime_detroit.c").read_text()
services = (src / "runtime_services.c").read_text()
def section(code, start, end):
    return code[code.index(start):code.index(end, code.index(start))]
def fn_line(code, name):
    return re.search(r"^static ABI .*?\b" + name + r"\([^\n]*\n", code, re.M).group()

# Compile the actual non-SDL Detroit fallback implementations and the selected
# offline service functions used in the explicit-stub classifier.
providers = section(detroit, "#define SAID", "/* ---- libSceAudio3d:")
providers += section(detroit, "static ABI int32_t mastering_ok", "static const RuntimeExport exports[]")
providers += "\nstatic int32_t net_errno;\n"
for label in ["NET_ENETUNREACH", "HTTP_NETWORK", "NP_SIGNED_OUT", "AUDIO_IN_NOT_OPENED"]:
    providers += re.search(r"^#define " + label + r" .+$", services, re.M).group() + "\n"
for name in ["net_unreachable", "ok_void", "http_fail", "np_signed_out", "voice_read",
             "voice_write", "audio_in_open"]:
    providers += fn_line(services, name)
if "int runtime_detroit_explicit_stub(" in detroit:
    providers += detroit[detroit.index("int runtime_detroit_explicit_stub("):]
    providers += services[services.index("int runtime_services_explicit_stub("):]

header = r'''
#define _GNU_SOURCE
#include "runtime.h"
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <inttypes.h>
#include <string.h>
#include <assert.h>
#include <time.h>
#include <math.h>
#include <sys/stat.h>
#include <unistd.h>
typedef struct { uint64_t address, size, flags; } Segment;
typedef struct { uint64_t target, kind, value, addend; } Reloc;
static uint64_t import_count;
static char (*names)[128];
static unsigned char *image;
static size_t page_size=4096;
static int strict_mode;
static void fail(const char *message) { fputs(message,stderr); exit(1); }
static int32_t guest_errno;
int32_t *runtime_errno(void) {return &guest_errno;}
'''
resolver = r'''
/* Fixture resolver provides actual fallback function addresses, not a fake
 * classification; native bindings and unresolved traps come from the loader. */
uintptr_t runtime_resolve(const char *name, int is_data) {
    if(strict_mode) return 0;
    if(!strcmp(name,"runtime#lib#mod") && !is_data) return 0x1000;
    if(!strcmp(name,"detroit-stub") && !is_data) return (uintptr_t)video_recording_ok;
    if(!strcmp(name,"service-stub") && !is_data) return (uintptr_t)ok_void;
    if(!strcmp(name,"data") && is_data) return 0x2000;
    return 0;
}
const char *runtime_import_name(const char *name) {
    if(!strcmp(name,"detroit-stub")) return "sceVideoRecordingStart";
    if(!strcmp(name,"service-stub")) return "sceHttpSetNonblock";
    if(!strcmp(name,"runtime#lib#mod")) return "runtime function";
    return "unknown \"name\"\\\t";
}
'''
map_fn = section(probe, "static int mapped(", "/* Patches may")
if "static void apply_import_relocations(" in probe:
    relocation_fn = section(probe, "static void apply_import_relocations(", "/* Patches may")
    report_header = '#include "runtime_import_report.h"\n'
else:
    # Execute the previous production loop unchanged for a meaningful red test.
    relocation_fn = r'''
static void apply_import_relocations(Segment *segments, uint64_t ns, const Reloc *relocs,
                                     uint64_t nr, const uint64_t *bindings,
                                     const uint64_t *binding_kinds, int native_libc,
                                     int strict_imports, unsigned char *traps,
                                     unsigned char *data_traps, const char *report_dir) {
    (void)strict_imports; (void)report_dir;
''' + section(probe, "    unsigned char *unbound_seen", "    /* The Hunter's Dream") + "\n}\n"
    report_header = ""
# In the updated source mapped() and apply_import_relocations() are adjacent.
map_fn = map_fn.split("static void apply_import_relocations(",1)[0]

fixture = r'''
static char fixture_names[][128]={"runtime#lib#mod","detroit-stub","service-stub","data",
    "native","missing\"\\\t\001\xff","unused"};
static unsigned char buf[4096], traps[7*32], data_traps[7*4096];
static const Segment seg[]={{0,sizeof(buf),7}};
static const Reloc relocs[]={
    {0,1,5,0},{8,1,0,0},{16,1,1,0},{24,1,2,0},
    {32,2,3,7},{40,1,4,0},{48,2,5,9},{56,1,0,0},
    {64,0,256,0},{72,1,3,0},
};
static const uint64_t bindings[]={128,0,0,0,200,0,0};
static const uint64_t kinds[]={1,0,0,0,1,0,0};
static uintptr_t at(unsigned offset) {uintptr_t p; memcpy(&p,buf+offset,8);return p;}
int main(int argc,char **argv) {
    assert(argc==3);
    strict_mode=atoi(argv[2]);
    names=fixture_names;import_count=sizeof(fixture_names)/sizeof(fixture_names[0]);image=buf;
    apply_import_relocations((Segment *)seg,1,relocs,sizeof(relocs)/sizeof(relocs[0]),bindings,
                             kinds,!strict_mode,strict_mode,traps,data_traps,argv[1]);
    assert(at(0)==(uintptr_t)(traps+5*32));
    assert(at(48)==(uintptr_t)(data_traps+5*4096+9));
    assert(at(64)==(uintptr_t)(buf+256));
    assert(at(72)==(uintptr_t)(traps+3*32));
    if(strict_mode) {
        assert(at(8)==(uintptr_t)traps);
        assert(at(40)==(uintptr_t)(traps+4*32));
    } else {
        assert(at(8)==0x1000 && at(56)==0x1000); /* runtime before native binding */
        assert(at(16)==(uintptr_t)video_recording_ok);
        assert(at(24)==(uintptr_t)ok_void);
        assert(at(32)==0x2007);
        assert(at(40)==(uintptr_t)(buf+200));
    }
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp); c=p/"imports.c"; exe=p/"imports"
    c.write_text(header + report_header + providers + resolver + map_fn + relocation_fn + fixture)
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-pthread","-I",str(src),str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe),tmp,"0"],check=True)
    report=p/"imports-report.json"
    assert report.is_file(), "loader did not publish imports-report.json"
    raw=report.read_bytes(); result=json.loads(raw)
    assert result["schema_version"]==1 and result["strict_imports"] is False
    assert result["declared_imports"]==7 and result["unreferenced_imports"]==1
    rows=result["imports"]
    assert [(r["index"],r["kind"],r["status"],r["relocations"]) for r in rows]==[
        (0,"function","resolved_runtime",2),(1,"function","explicit_stub",1),
        (2,"function","explicit_stub",1),(3,"function","unresolved",1),
        (3,"data","resolved_runtime",1),(4,"function","resolved_native",1),
        (5,"function","unresolved",1),(5,"data","unresolved",1)]
    assert rows[6]["nid"]=='missing"\\\t\x01\xff'
    assert rows[1]["symbol"]=="sceVideoRecordingStart"
    assert result["counts"]=={"resolved_runtime":2,"resolved_native":1,"explicit_stub":2,"unresolved":3}
    subprocess.run([str(exe),tmp,"0"],check=True)
    assert report.read_bytes()==raw, "non-deterministic report"
    subprocess.run([str(exe),tmp,"1"],check=True)
    result=json.loads(report.read_bytes())
    assert result["strict_imports"] is True and result["counts"]["unresolved"]==8
    assert sum(r["relocations"] for r in result["imports"])==9
    # Force publication failure, not a loader failure. A directory in place
    # of the output must survive, and no misleading temporary file remains.
    report.unlink(); report.mkdir()
    subprocess.run([str(exe),tmp,"0"],check=True)
    assert report.is_dir() and not (p/"imports-report.json.tmp").exists()
    print("PASS: runtime/native/stub/trap provenance, dedup, mixed kinds, strict mode, JSON escapes/determinism, publication failure")
