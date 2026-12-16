# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile production SaveData and file mounts; exercise termination and restart."""
import os
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
# Keep real mount/path/open/close code, omit Windows-specific trailing adapters.
file_code = (src / "runtime_file.c").read_text().split("static int host_fd(int fd)", 1)[0]
file_code += """
int runtime_file_translate(const char *guest, char *out, size_t size) {
    return translate(guest, out, size);
}
"""
test = r'''
#include "runtime_savedata.c"
#include <assert.h>
#include <fcntl.h>

static int quit_notifications;
void runtime_quit_on_save_done(void) { ++quit_notifications; }
void runtime_quit_on_open(const char *guest) { (void)guest; }
void runtime_memory_pager_pin(const void *p, uint64_t n, int delta) {
    (void)p; (void)n; (void)delta;
}
/* Pause memory_io after its initial state check but before its lock, so
 * termination of that session can be forced deterministically. */
static pthread_mutex_t timing_lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t timing_cv=PTHREAD_COND_INITIALIZER;
static int timing_gate, timing_entered;
int runtime_file_timing(void) {
    pthread_mutex_lock(&timing_lock);
    if(timing_gate) {
        timing_entered=1;
        pthread_cond_broadcast(&timing_cv);
        while(timing_gate) pthread_cond_wait(&timing_cv,&timing_lock);
    }
    pthread_mutex_unlock(&timing_lock);
    return 0;
}
double runtime_file_clock_ms(void) { return 0; }
void runtime_file_note_time(const char *op, const char *what, uint64_t n,
                            int64_t result, double start) {
    (void)op; (void)what; (void)n; (void)result; (void)start;
}
uintptr_t runtime_lookup(const RuntimeExport *table, size_t count, const char *nid) {
    for (size_t i=0; i<count; ++i)
        if (!strcmp(table[i].name, nid)) return (uintptr_t)table[i].function;
    return 0;
}
static const int32_t expected_busy = (int32_t)0x809F0003;
static const DirName checkpoint = {.data="checkpoint"};
static const Mount2 cfg = {.user=1, .dir=&checkpoint, .mode=2 | MODE_CREATE2};

static void expect_memory(const char *path, const char *bytes) {
    char got[8]={0};
    FILE *f=fopen(path,"rb"); assert(f);
    assert(fread(got,1,sizeof(got),f)==sizeof(got));
    assert(!memcmp(got,bytes,sizeof(got)));
    assert(!fclose(f));
}

static int32_t delayed_read_status;
static void *read_thread(void *unused) {
    (void)unused;
    char buf[8]={0};
    delayed_read_status=memory_get(1,buf,sizeof(buf),0);
    return NULL;
}

static pthread_barrier_t start;
static int32_t mount_status, terminate_status;
static MountResult raced;
static void *mount_thread(void *unused) {
    (void)unused;
    pthread_barrier_wait(&start);
    mount_status=save_mount2(&cfg,&raced);
    return NULL;
}
static void *terminate_thread(void *unused) {
    (void)unused;
    pthread_barrier_wait(&start);
    terminate_status=save_terminate();
    return NULL;
}

int main(void) {
    assert(save_terminate()==ERR_NOT_INITIALIZED);
    runtime_savedata_configure("CUSA08344");
    runtime_file_configure("game","user");
    assert(!save_initialize(NULL));
    assert(!memory_setup(1,8,NULL));
    char original[]="old-save";
    assert(!memory_set(1, original, 8, 0));

    MountResult a={0}, b={0};
    DirName dir2={.data="second"};
    Mount2 cfg2={.user=1,.dir=&dir2,.mode=2|MODE_CREATE2};
    assert(!save_mount2(&cfg,&a));
    assert(!save_mount2(&cfg2,&b));
    char path[1024];
    assert(!runtime_file_translate(a.point.data,path,sizeof(path)));
    assert(runtime_savedata_mounted()==2);

    /* The busy result must preserve the active service and both mounts. */
    assert(save_terminate()==expected_busy);
    assert(runtime_savedata_mounted()==2);
    assert(!runtime_file_translate(a.point.data,path,sizeof(path)));
    assert(!runtime_file_translate(b.point.data,path,sizeof(path)));
    assert(!save_umount(&a.point));
    assert(quit_notifications==1);
    assert(runtime_file_translate(a.point.data,path,sizeof(path))==ENOENT);
    assert(save_terminate()==expected_busy);
    assert(!save_umount(&b.point));
    assert(quit_notifications==2);
    assert(runtime_savedata_mounted()==0);

    /* Session state is invalidated, not the persisted bytes. */
    assert(!save_terminate());
    assert(save_terminate()==ERR_NOT_INITIALIZED);
    char buf[8]={0};
    assert(memory_get(1,buf,sizeof(buf),0)==ERR_NOT_INITIALIZED);
    assert(!save_initialize(NULL));
    assert(memory_get(1,buf,sizeof(buf),0)==ERR_MEMORY_NOT_READY);
    char replacement[]="bad-save";
    assert(memory_set(1,replacement,8,0)==ERR_MEMORY_NOT_READY);
    MemoryData2 range={.buf=replacement,.size=8,.offset=0};
    MemorySet2 set2={.user=1,.data=&range,.count=1};
    MemoryGet2 get2={.user=1,.data=&range};
    assert(memory_set2(&set2)==ERR_MEMORY_NOT_READY);
    assert(memory_get2(&get2)==ERR_MEMORY_NOT_READY);
    expect_memory("user/savedata/1/CUSA08344.memory/memory.dat",original);
    assert(!memory_setup(1,8,NULL));
    assert(!memory_get(1,buf,sizeof(buf),0));
    assert(!memcmp(buf,original,8));

    /* A call that passed the fast check cannot act on a terminated session. */
    pthread_t reader;
    pthread_mutex_lock(&timing_lock);
    timing_gate=1; timing_entered=0;
    pthread_mutex_unlock(&timing_lock);
    assert(!pthread_create(&reader,NULL,read_thread,NULL));
    pthread_mutex_lock(&timing_lock);
    while(!timing_entered) pthread_cond_wait(&timing_cv,&timing_lock);
    pthread_mutex_unlock(&timing_lock);
    assert(!save_terminate());
    pthread_mutex_lock(&timing_lock);
    timing_gate=0;
    pthread_cond_broadcast(&timing_cv);
    pthread_mutex_unlock(&timing_lock);
    assert(!pthread_join(reader,NULL));
    assert(delayed_read_status==ERR_NOT_INITIALIZED);
    assert(!save_initialize(NULL));

    /* Exhausting the actual file-mount table must not create a live save slot. */
    for(int i=0;i<11;++i) {
        char guest[32]; snprintf(guest,sizeof(guest),"/dummy%d",i);
        assert(!runtime_file_mount(guest,"user"));
    }
    assert(save_mount2(&cfg,&a)==ERR_INTERNAL);
    assert(runtime_savedata_mounted()==0);
    assert(!save_terminate());
    for(int i=0;i<11;++i) {
        char guest[32]; snprintf(guest,sizeof(guest),"/dummy%d",i);
        runtime_file_unmount(guest);
    }

    /* Concurrent mount vs terminate: exactly one operation can succeed first. */
    assert(!pthread_barrier_init(&start,NULL,2));
    for(int i=0;i<64;++i) {
        assert(!save_initialize(NULL));
        pthread_t m,t;
        assert(!pthread_create(&m,NULL,mount_thread,NULL));
        assert(!pthread_create(&t,NULL,terminate_thread,NULL));
        assert(!pthread_join(m,NULL)); assert(!pthread_join(t,NULL));
        if(mount_status==0) {
            assert(terminate_status==expected_busy);
            assert(runtime_savedata_mounted()==1);
            assert(!save_umount(&raced.point));
            assert(!save_terminate());
        } else {
            assert(mount_status==ERR_NOT_INITIALIZED && terminate_status==0);
            assert(runtime_savedata_mounted()==0);
        }
        assert(runtime_file_translate("/savedata0",path,sizeof(path))==ENOENT);
    }
    assert(!pthread_barrier_destroy(&start));
    expect_memory("user/savedata/1/CUSA08344.memory/memory.dat",original);
    puts("PASS: busy termination, real unmount, fresh session, persisted bytes, delayed call rejected, mount exhaustion, 64 concurrent lifecycle rounds");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    harness = p / "lifecycle.c"
    filesystem = p / "filesystem.c"
    exe = p / "lifecycle"
    harness.write_text(test)
    filesystem.write_text(file_code)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(src), str(harness), str(filesystem), "-o", str(exe)],
                   check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True, timeout=30)
