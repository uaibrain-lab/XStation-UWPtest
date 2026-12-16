# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise real SaveData mount lifetime with deterministic in-flight I/O."""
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
fixture = r'''
#define _GNU_SOURCE
#include "runtime_savedata.c"
#include <assert.h>
#include <fcntl.h>
#include <stdarg.h>

enum { GATE_NONE, GATE_OPEN, GATE_RENAME, GATE_TRUNCATE };
static pthread_mutex_t gate_lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv=PTHREAD_COND_INITIALIZER;
static int gate_kind, entered, released, fail_rename;
static _Thread_local int worker;
static int gate(int kind) {
    if (!worker) return 0;
    pthread_mutex_lock(&gate_lock);
    int fail=0;
    if (kind==gate_kind) {
        entered=1;pthread_cond_broadcast(&gate_cv);
        while (!released) pthread_cond_wait(&gate_cv,&gate_lock);
        fail=fail_rename;
    }
    pthread_mutex_unlock(&gate_lock);
    return fail;
}
static void arm(int kind,int fail) {
    pthread_mutex_lock(&gate_lock);
    gate_kind=kind;entered=released=0;fail_rename=fail;
    pthread_mutex_unlock(&gate_lock);
}
static void await_gate(void) {
    pthread_mutex_lock(&gate_lock);
    while (!entered) pthread_cond_wait(&gate_cv,&gate_lock);
    pthread_mutex_unlock(&gate_lock);
}
static void resume_gate(void) {
    pthread_mutex_lock(&gate_lock);released=1;
    pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_lock);
}
int __real_open(const char *path,int flags,...);
int __wrap_open(const char *path,int flags,...) {
    int mode=0;
    if (flags&O_CREAT) { va_list ap;va_start(ap,flags);mode=va_arg(ap,int);va_end(ap); }
    (void)gate(GATE_OPEN);
    return __real_open(path,flags,mode);
}
int __real_rename(const char *from,const char *to);
int __wrap_rename(const char *from,const char *to) {
    if (gate(GATE_RENAME)) { errno=EIO;return -1; }
    return __real_rename(from,to);
}
int __real_truncate(const char *path,off_t length);
int __wrap_truncate(const char *path,off_t length) {
    if (gate(GATE_TRUNCATE)) { errno=EIO;return -1; }
    return __real_truncate(path,length);
}
static int quit_notifications;
void runtime_quit_on_save_done(void) { ++quit_notifications; }
void runtime_quit_on_open(const char *p) {(void)p;}
void runtime_memory_pager_pin(const void *p,uint64_t n,int d){(void)p;(void)n;(void)d;}
void runtime_memory_io_backpressure(uint64_t n){(void)n;}
const char *runtime_thread_current_name(void){return "fixture";}
static _Thread_local int32_t guest_errno;
int32_t *runtime_errno(void){return &guest_errno;}
int32_t runtime_guest_errno(int n){return n;}
uintptr_t runtime_lookup(const RuntimeExport *t,size_t n,const char *name){
    for(size_t i=0;i<n;++i)if(!strcmp(t[i].name,name))return (uintptr_t)t[i].function;
    return 0;
}
typedef int64_t (ABI *Rename)(const char *,const char *);
typedef int64_t (ABI *Truncate)(const char *,int64_t);
static const DirName one={.data="one"},two={.data="two"},three={.data="three"};
static const Mount2 cfg1={.user=1,.dir=&one,.mode=2|MODE_CREATE2},
                    cfg2={.user=1,.dir=&two,.mode=2|MODE_CREATE2},
                    cfg3={.user=1,.dir=&three,.mode=2|MODE_CREATE2};
static const char host[]="user/savedata/1/CUSA08344/one/checkpoint";
static const char guest[]="/savedata0/checkpoint";
static void put(const char *path,const char *bytes){
    FILE *f=fopen(path,"wb");assert(f);assert(fwrite(bytes,1,strlen(bytes),f)==strlen(bytes));assert(!fclose(f));
}
static void expect(const char *path,const char *bytes){
    FILE *f=fopen(path,"rb");char buf[32]={0};assert(f);
    assert(fread(buf,1,sizeof(buf),f)==strlen(bytes));assert(!memcmp(buf,bytes,strlen(bytes)));assert(!fclose(f));
}
static int64_t result;
static int close_fd;
static void *open_thread(void *p){
    worker=1;result=runtime_file_open((const char *)p,0,0);return NULL;
}
static void *close_thread(void *p){
    (void)p;worker=1;result=runtime_file_close(close_fd);return NULL;
}
static void *rename_thread(void *p){
    (void)p;worker=1;Rename rename_fn=(Rename)runtime_file_resolve("rename");
    result=rename_fn("/savedata0/checkpoint","/savedata1/new");
    assert(result!=-1||guest_errno==EIO);return NULL;
}
static void *truncate_thread(void *p){
    (void)p;worker=1;Truncate fn=(Truncate)runtime_file_resolve("truncate");
    result=fn(guest,1);assert(result==-1&&guest_errno==EIO);return NULL;
}
static void busy(const MountPoint *point){
    int before=quit_notifications;
    assert(save_umount(point)==ERR_BUSY);
    assert(quit_notifications==before);
}
int main(void){
    alarm(15);
    assert(!mkdir("game",0700));
    runtime_savedata_configure("CUSA08344");
    runtime_file_configure("game","user");
    assert(!save_initialize(NULL));
    MountResult a={0},b={0},c={0},again={0};
    assert(!save_mount2(&cfg1,&a));assert(!strcmp(a.point.data,"/savedata0"));
    put(host,"old");

    int fd=(int)runtime_file_open(guest,0,0);assert(fd>=3);
    /* BASELINE: unmount incorrectly succeeds despite the live descriptor. */
    busy(&a.point);
    assert(runtime_savedata_mounted()==1);
    assert(runtime_file_mount_mode("/savedata0","user",1)<0);
    assert(save_terminate()==ERR_BUSY);
    assert(save_mount2(&cfg1,&again)==ERR_BAD_MOUNTED);
    Delete del={.user=1,.dir=&one};
    assert(save_delete(&del)==ERR_BAD_MOUNTED);
    char buf[8]={0};assert(runtime_file_read(fd,buf,sizeof(buf))==3&&!memcmp(buf,"old",3));
    assert(!runtime_file_close(fd));

    fd=(int)runtime_file_open("/savedata0",0x20000,0);assert(fd>=3);
    busy(&a.point);assert(!runtime_file_close(fd));

    assert(!save_mount2(&cfg2,&b));assert(!save_mount2(&cfg3,&c));
    int third=(int)runtime_file_open("/savedata2",0x20000,0);assert(third>=3);
    /* Removing another mount compacts the table; the lease must still identify
       the right mount, not an outdated table index. */
    assert(!save_umount(&b.point));busy(&c.point);
    assert(!runtime_file_close(third));assert(!save_umount(&c.point));
    assert(!save_mount2(&cfg2,&b));assert(!strcmp(b.point.data,"/savedata1"));

    pthread_t t;
    arm(GATE_OPEN,0);
    assert(!pthread_create(&t,NULL,open_thread,(void *)guest));
    await_gate();busy(&a.point);resume_gate();
    assert(!pthread_join(t,NULL));assert(result>=3);
    busy(&a.point);assert(!runtime_file_close((int)result));
    /* Failed host open after path translation must release its lease. */
    assert(runtime_file_open("/savedata0/missing",0,0)==-ENOENT);

    /* Block a path rename after both translations; both mounts stay busy.
       Returning an injected error must release both operation references. */
    arm(GATE_RENAME,1);assert(!pthread_create(&t,NULL,rename_thread,NULL));
    await_gate();busy(&a.point);busy(&b.point);resume_gate();
    assert(!pthread_join(t,NULL));assert(result==-1);expect(host,"old");
    Rename rename_fn=(Rename)runtime_file_resolve("rename");
    assert(rename_fn(guest,"/missing_mount/new")==-1&&guest_errno==ENOENT);
    assert(!save_umount(&b.point));

    arm(GATE_TRUNCATE,1);assert(!pthread_create(&t,NULL,truncate_thread,NULL));
    await_gate();busy(&a.point);resume_gate();
    assert(!pthread_join(t,NULL));assert(result==-1);expect(host,"old");

    /* Close clears the descriptor table before publishing its copy. The
       mount must remain busy throughout final rename (success or failure). */
    for(int failure=1;failure>=0;--failure){
        close_fd=(int)runtime_file_open(guest,2|0x400,0600);assert(close_fd>=3);
        assert(runtime_file_write(close_fd,"new",3)==3);
        busy(&a.point);
        arm(GATE_RENAME,failure);assert(!pthread_create(&t,NULL,close_thread,NULL));
        await_gate();busy(&a.point);
        assert(save_delete(&del)==ERR_BAD_MOUNTED);
        assert(save_mount2(&cfg1,&again)==ERR_BAD_MOUNTED);
        expect(host,"old");resume_gate();
        assert(!pthread_join(t,NULL));assert(result==(failure?-EIO:0));
        expect(host,failure?"old":"new");
        assert(!save_umount(&a.point));
        assert(runtime_file_open(guest,0,0)==-ENOENT);
        assert(!save_mount2(&cfg1,&a));assert(!strcmp(a.point.data,"/savedata0"));
    }
    assert(!save_umount(&a.point));assert(!runtime_savedata_mounted());
    assert(!save_terminate());
    puts("PASS: mount BUSY for file/directory/open/rename/truncate/close, cross-mount removal, errors release references, remount and persisted bytes");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    a, b, exe = p / "filesystem.c", p / "fixture.c", p / "unmount"
    a.write_text(clock)
    b.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(src), str(a), str(b), "-Wl,--wrap=open",
                    "-Wl,--wrap=rename", "-Wl,--wrap=truncate", "-o", str(exe)], check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True, timeout=20)
