# SPDX-License-Identifier: GPL-2.0-or-later
"""SaveDataDialog result isolation with the production filesystem and metadata reader."""
import os
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
clock = r'''
#define _GNU_SOURCE
typedef struct { long long QuadPart; } LARGE_INTEGER;
static int QueryPerformanceFrequency(LARGE_INTEGER *c) { c->QuadPart=1000; return 1; }
static int QueryPerformanceCounter(LARGE_INTEGER *c) { c->QuadPart=0; return 1; }
static unsigned long GetCurrentThreadId(void) { return 0; }
#include "runtime_file.c"
'''
# Only external SDL/GPU boundaries are shimmed; no alternate dialog logic.
sdl = r'''
#ifndef SDL_FIXTURE_H
#define SDL_FIXTURE_H
#include <strings.h>
typedef struct { unsigned type; } SDL_Event;
#define SDL_EVENT_QUIT 0x100
static inline int SDL_PushEvent(SDL_Event *event) { (void)event; return 1; }
#define SDL_strcasecmp strcasecmp
#endif
'''
fixture = r'''
#define _GNU_SOURCE
#include "runtime_services.c"
#include <assert.h>
#include <unistd.h>
#include <sys/stat.h>

static int fail_begin, pending, answer, opens;
static char reply[64], prompt_text[2048];
int runtime_text_input_begin(const char *initial,const char *prompt) {
    assert(initial && prompt);
    ++opens;
    if(fail_begin || pending)return 0;
    snprintf(prompt_text,sizeof(prompt_text),"%s",prompt);
    pending=1; return 1;
}
int runtime_text_input_poll(char *text,uint64_t capacity) {
    if(!pending || !answer)return 0;
    int result=answer;answer=pending=0;
    snprintf(text,(size_t)capacity,"%s",reply);
    return result;
}
static void respond(int state,const char *text) {
    assert(pending); answer=state;snprintf(reply,sizeof(reply),"%s",text);
}
int runtime_rebirth(void){return 0;}
int runtime_rebirth_free_level(int level){(void)level;return 0;}
uintptr_t bbgpu_resolve(const char *name){(void)name;return 0;}
const char *runtime_symbol(const char *name){return name;}
void runtime_memory_pager_pin(const void *p,uint64_t n,int delta){(void)p;(void)n;(void)delta;}
void runtime_memory_io_backpressure(uint64_t n){(void)n;}
const char *runtime_thread_current_name(void){return "fixture";}
static int32_t guest_errno;
int32_t *runtime_errno(void){return &guest_errno;}
int32_t runtime_guest_errno(int n){return n;}
uintptr_t runtime_lookup(const RuntimeExport *t,size_t n,const char *name) {
    for(size_t i=0;i<n;++i)if(!strcmp(t[i].name,name))return (uintptr_t)t[i].function;
    return 0;
}
typedef int32_t (ABI *NoArgs)(void);
typedef int32_t (ABI *Open)(const SaveDialogParam *);
typedef int32_t (ABI *Result)(SaveDialogResult *);
static NoArgs status,init,term;
static Open open_dialog;
static Result result;
static const char title[10]="CUSA08344";
static const char directories[][32]={"slot","slot2"};
static const char *old_user="old";
static const char *new_user="new";
static const char bad_title[10]={'N','O','T','T','E','R','M','I','N','A'};
static void expect_result(unsigned mode,unsigned code,unsigned button,void *user,
                          const char *dir,const char *metadata) {
    char name[32];unsigned char info[1328];
    memset(name,0x5a,sizeof(name));memset(info,0x5a,sizeof(info));
    SaveDialogResult out={.directory=name,.parameter=info};
    assert(!result(&out));
    fprintf(stderr,"result mode=%u code=%u button=%u, directory=%.*s, metadata=%.*s\n",
            out.mode,out.result,out.button,32,name,20,(char*)info);
    assert(out.mode==mode&&out.result==code&&out.button==button&&out.user==user);
    if(dir)assert(!strcmp(name,dir));else assert(name[0]==0x5a);
    if(metadata)assert(!strcmp((char*)info,metadata));else assert(info[0]==0x5a);
}
int main(void) {
    alarm(8);
    unsetenv("BB_ONLINE");unsetenv("BB_SAVE_PICK");
    assert(!mkdir("game",0700));
    runtime_savedata_configure("CUSA08344");runtime_file_configure("game","user");
    NoArgs common=(NoArgs)runtime_services_resolve("sceCommonDialogInitialize");
    init=(NoArgs)runtime_services_resolve("sceSaveDataDialogInitialize");
    term=(NoArgs)runtime_services_resolve("sceSaveDataDialogTerminate");
    status=(NoArgs)runtime_services_resolve("sceSaveDataDialogGetStatus");
    open_dialog=(Open)runtime_services_resolve("sceSaveDataDialogOpen");
    result=(Result)runtime_services_resolve("sceSaveDataDialogGetResult");
    assert(common&&init&&term&&status&&open_dialog&&result);
    assert(!common()&&!init());
    SaveDialogItems items={.user=1,.title=title,.directories=directories,.count=2};
    SaveDialogParam param={.base={.size=sizeof(SaveDialogBase)},.size=sizeof(SaveDialogParam),
                          .mode=1,.type=2,.items=&items,.user=(void*)old_user};
    assert(!open_dialog(&param));assert(status()==2);
    respond(1,"1");assert(status()==3);
    expect_result(1,0,0,(void*)old_user,"slot","user-one");

    /* Bridge refuses to open the next list. Old finished result must remain
       entirely coherent, even if user 2 has a save with the same name. */
    items.user=2;param.user=(void*)new_user;
    fail_begin=1;
    assert(open_dialog(&param)==(int32_t)0x80B8000F);
    assert(status()==3);
    expect_result(1,0,0,(void*)old_user,"slot","user-one");
    fail_begin=0;

    /* Invalid late field must not mix new user/title with old selection. */
    items.title=bad_title;int calls=opens;
    assert(open_dialog(&param)==(int32_t)0x80B8000A);
    assert(opens==calls&&status()==3);
    expect_result(1,0,0,(void*)old_user,"slot","user-one");

    /* Retry valid request; new metadata only after successful opening. */
    items.title=title;
    assert(!open_dialog(&param));assert(status()==2);
    respond(1,"0");assert(status()==2); /* invalid choice, reprompt */
    assert(strstr(prompt_text,"2: slot2"));
    respond(1,"1");assert(status()==3);
    expect_result(1,0,0,(void*)new_user,"slot","user-two");

    /* Failed confirmation open also preserves the completed load result. */
    SaveSystemMessage message={.type=3};
    items.count=1;items.user=1;
    param.mode=3;param.type=1;param.user=(void*)old_user;param.system_message=&message;
    fail_begin=1;assert(open_dialog(&param)==(int32_t)0x80B8000F);fail_begin=0;
    expect_result(1,0,0,(void*)new_user,"slot","user-two");
    assert(!open_dialog(&param));assert(status()==2);
    respond(1,"NO");assert(status()==3);
    expect_result(3,0,2,(void*)old_user,"slot","user-one");
    items.user=2;param.user=(void*)new_user;param.mode=1;param.type=2;
    fail_begin=1;assert(open_dialog(&param)==(int32_t)0x80B8000F);fail_begin=0;
    expect_result(3,0,2,(void*)old_user,"slot","user-one");
    assert(!open_dialog(&param));respond(2,"");assert(status()==3);
    expect_result(1,1,0,(void*)new_user,NULL,NULL);

    /* Scripted load, progress, termination/re-init still work. */
    setenv("BB_SAVE_PICK","slot",1);
    calls=opens;assert(!open_dialog(&param));assert(status()==3&&opens==calls);
    expect_result(1,0,0,(void*)new_user,"slot","user-two");
    unsetenv("BB_SAVE_PICK");
    SaveProgress progress={0};param.mode=5;param.progress=&progress;
    assert(!open_dialog(&param));assert(status()==2);
    typedef int32_t (ABI *Progress)(uint32_t,uint32_t);
    Progress set_progress=(Progress)runtime_services_resolve("sceSaveDataDialogProgressBarSetValue");
    NoArgs close_dialog=(NoArgs)runtime_services_resolve("sceSaveDataDialogClose");
    assert(set_progress&&close_dialog&&!set_progress(0,50)&&!close_dialog());
    assert(status()==3);expect_result(5,0,0,(void*)new_user,NULL,NULL);
    assert(!term()&&status()==0&&!init()&&status()==1);
    assert(!term());
    puts("PASS: rejected SaveDataDialog opens leave previous user, slot, result and real metadata intact; retry, confirmation, cancel, auto-pick, progress and re-init");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    (p / "SDL3").mkdir()
    (p / "gpu").mkdir()
    (p / "SDL3/SDL.h").write_text(sdl)
    (p / "gpu/bbgpu.h").write_text("#include <stdint.h>\nuintptr_t bbgpu_resolve(const char *);\n")
    for user, name in [(1, b"user-one"), (2, b"user-two")]:
        metadata = p / f"user/savedata/{user}/CUSA08344/slot.sce_sys"
        metadata.mkdir(parents=True)
        (metadata / "param.bin").write_bytes(name.ljust(1328, b"\0"))
    a, b, exe = p / "filesystem.c", p / "fixture.c", p / "save_dialog"
    a.write_text(clock)
    b.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(p), "-I", str(src), str(a), str(b),
                    str(src / "runtime_savedata.c"), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True, timeout=12)
