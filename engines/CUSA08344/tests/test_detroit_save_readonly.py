# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise SaveData read-only mounts through the real filesystem and guest ABI."""
import os
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
# Linux supplies the timing primitives that the production file's Windows-only
# telemetry references; filesystem operations and SaveData stay unmodified.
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

static int injected_sync, injected_rename;
int __real_fsync(int fd);
int __real_rename(const char *from,const char *to);
int __wrap_fsync(int fd) {
    if (injected_sync) { errno=EIO; return -1; }
    return __real_fsync(fd);
}
int __wrap_rename(const char *from,const char *to) {
    if (injected_rename) { errno=EIO; return -1; }
    return __real_rename(from,to);
}
void runtime_quit_on_open(const char *p) {(void)p;}
void runtime_quit_on_save_done(void) {}
void runtime_memory_pager_pin(const void *p,uint64_t n,int delta) {(void)p;(void)n;(void)delta;}
void runtime_memory_io_backpressure(uint64_t n) {(void)n;}
const char *runtime_thread_current_name(void) {return "fixture";}
static int32_t guest_errno;
int32_t *runtime_errno(void) {return &guest_errno;}
int32_t runtime_guest_errno(int n) {return n;}
uintptr_t runtime_lookup(const RuntimeExport *t,size_t n,const char *name) {
    for(size_t i=0;i<n;++i) if(!strcmp(t[i].name,name)) return (uintptr_t)t[i].function;
    return 0;
}
typedef int64_t (ABI *PathMode)(const char *,int);
typedef int64_t (ABI *PathOnly)(const char *);
typedef int64_t (ABI *Rename)(const char *,const char *);
typedef int64_t (ABI *Truncate)(const char *,int64_t);
typedef int64_t (ABI *Ftruncate)(int,int64_t);
typedef int64_t (ABI *Open)(const char *,int,int);
typedef int64_t (ABI *Pwrite)(int,const void *,uint64_t,int64_t);

static void put(const char *path,const char *bytes) {
    FILE *f=fopen(path,"wb");assert(f);
    assert(fwrite(bytes,1,strlen(bytes),f)==strlen(bytes));assert(!fclose(f));
}
static void expect(const char *path,const char *bytes) {
    char b[32]={0};FILE *f=fopen(path,"rb");assert(f);
    assert(fread(b,1,sizeof(b),f)==strlen(bytes));assert(!memcmp(b,bytes,strlen(bytes)));assert(!fclose(f));
}
static const char checkpoint[]="user/savedata/1/CUSA08344/slot/checkpoint";
static const char stale[]="user/savedata/1/CUSA08344/slot/checkpoint.99.bbtmp";
static const char iconpath[]="user/savedata/1/CUSA08344/slot.sce_sys/icon0.png";
static const char guest[]="/savedata0/checkpoint";

int main(void) {
    runtime_savedata_configure("CUSA08344");
    assert(!mkdir("game",0700));
    runtime_file_configure("game","user");
    assert(!save_initialize(NULL));
    const DirName name={.data="slot"};
    Mount2 m={.user=1,.dir=&name,.mode=2|MODE_CREATE2};
    MountResult a={0};
    assert(!save_mount2(&m,&a));
    assert(!strcmp(a.point.data,"/savedata0"));
    put(checkpoint,"original");
    assert(!mkdir("user/savedata/1/CUSA08344/slot/sub",0700));
    Icon old={.buffer="old-icon",.buffer_size=8,.data_size=8};
    assert(!save_icon(&a.point,&old));
    assert(!save_umount(&a.point));
    put(stale,"interrupted");

    m.mode=MODE_RDONLY;
    assert(!save_mount2(&m,&a));
    assert(!strcmp(a.point.data,"/savedata0"));
    int fd=(int)runtime_file_open(guest,0,0);
    assert(fd>=3);
    char b[16]={0};
    assert(runtime_file_read(fd,b,sizeof(b))==8&&!memcmp(b,"original",8));
    assert(!runtime_file_close(fd));

    /* The baseline opens a writable temp despite MODE_RDONLY. */
    assert(runtime_file_open(guest,2,0600)==-EROFS);
    assert(runtime_file_open(guest,1,0600)==-EROFS);
    assert(runtime_file_open(guest,0x400,0600)==-EROFS);
    assert(runtime_file_open("/savedata0/new",0x200,0600)==-EROFS);
    assert(runtime_file_open(guest,0x8,0600)==-EROFS);
    int rootfd=(int)runtime_file_open("/savedata0",0x20000,0);assert(rootfd>=3);assert(!runtime_file_close(rootfd));
    /* The directory descriptor will be closed before unmount. */
    int d=(int)runtime_file_open("/savedata0/sub",0x20000,0);assert(d>=3);assert(!runtime_file_close(d));

    Open sce_open=(Open)runtime_file_resolve("sceKernelOpen");
    Open posix_open=(Open)runtime_file_resolve("open");
    PathMode access_fn=(PathMode)runtime_file_resolve("access");
    PathOnly unlink_fn=(PathOnly)runtime_file_resolve("unlink");
    PathOnly rmdir_fn=(PathOnly)runtime_file_resolve("rmdir");
    PathMode mkdir_fn=(PathMode)runtime_file_resolve("mkdir");
    PathMode chmod_fn=(PathMode)runtime_file_resolve("sceKernelChmod");
    Rename rename_fn=(Rename)runtime_file_resolve("rename");
    Truncate truncate_fn=(Truncate)runtime_file_resolve("truncate");
    Ftruncate ftruncate_fn=(Ftruncate)runtime_file_resolve("ftruncate");
    Pwrite pwrite_fn=(Pwrite)runtime_file_resolve("pwrite");
    assert(sce_open(guest,2,0)==(int32_t)0x8002001e);
    assert(posix_open(guest,2,0)==-1&&guest_errno==EROFS);
    assert(!access_fn(guest,R_OK));
    assert(access_fn(guest,W_OK)==-1&&guest_errno==EROFS);
    assert(unlink_fn(guest)==-1&&guest_errno==EROFS);
    assert(rmdir_fn("/savedata0/sub")==-1&&guest_errno==EROFS);
    assert(mkdir_fn("/savedata0/newdir",0700)==-1&&guest_errno==EROFS);
    assert(chmod_fn(guest,0600)==(int32_t)0x8002001e);
    assert(truncate_fn(guest,1)==-1&&guest_errno==EROFS);
    put("user/data/external","other");
    assert(rename_fn(guest,"/data/moved")==-1&&guest_errno==EROFS);
    assert(rename_fn("/data/external",guest)==-1&&guest_errno==EROFS);
    fd=(int)runtime_file_open(guest,0,0);assert(fd>=3);
    assert(runtime_file_write(fd,"bad",3)==-EBADF);
    assert(pwrite_fn(fd,"bad",3,0)==-1&&guest_errno==EBADF);
    assert(ftruncate_fn(fd,1)==-1&&guest_errno==EBADF);
    assert(!runtime_file_close(fd));
    Icon replacement={.buffer="new-icon",.buffer_size=8,.data_size=8};
    assert(save_icon(&a.point,&replacement)==ERR_BAD_MOUNTED);
    expect(checkpoint,"original");expect(iconpath,"old-icon");expect(stale,"interrupted");
    expect("user/data/external","other");
    /* A separate writable SaveData mount remains writable while slot 0 is RO. */
    DirName other={.data="other"};
    Mount2 other_cfg={.user=1,.dir=&other,.mode=2|MODE_CREATE2};
    MountResult second={0};
    assert(!save_mount2(&other_cfg,&second));
    assert(!strcmp(second.point.data,"/savedata1"));
    fd=(int)runtime_file_open("/savedata1/real",2|0x200,0600);
    assert(fd>=3);assert(runtime_file_write(fd,"second",6)==6);assert(!runtime_file_close(fd));
    expect("user/savedata/1/CUSA08344/other/real","second");
    assert(!save_umount(&second.point));
    assert(access("user/savedata/1/CUSA08344/slot/new",F_OK));
    assert(access("user/savedata/1/CUSA08344/slot/newdir",F_OK));
    assert(!save_umount(&a.point));

    /* Reusing the same mount point as RW must clear the RO policy and perform
     * normal crash cleanup. Validate failures during commit keep old bytes. */
    m.mode=2;
    assert(!save_mount2(&m,&a));assert(!strcmp(a.point.data,"/savedata0"));
    assert(access(stale,F_OK));
    assert(!access_fn(guest,W_OK));
    for (int failure=0;failure<2;++failure) {
        fd=(int)runtime_file_open(guest,2|0x400,0600);assert(fd>=3);
        assert(runtime_file_write(fd,"broken",6)==6);
        injected_sync=failure==0;injected_rename=failure==1;
        assert(runtime_file_close(fd)==-EIO);
        injected_sync=injected_rename=0;
        expect(checkpoint,"original");
        DIR *files=opendir("user/savedata/1/CUSA08344/slot");assert(files);
        for(struct dirent *entry;(entry=readdir(files));) assert(!strstr(entry->d_name,".bbtmp"));
        closedir(files);
    }
    fd=(int)runtime_file_open(guest,2|0x400,0600);assert(fd>=3);
    assert(runtime_file_write(fd,"new",3)==3);assert(!runtime_file_close(fd));
    expect(checkpoint,"new");
    assert(!save_icon(&a.point,&replacement));expect(iconpath,"new-icon");
    assert(!mkdir_fn("/savedata0/newdir",0700));
    assert(!rmdir_fn("/savedata0/newdir"));
    assert(!save_umount(&a.point));
    /* The original Mount ABI and the Mount2 ABI must carry the same mode. */
    Mount1 legacy={.user=1,.dir=&name,.mode=MODE_RDONLY};
    assert(!save_mount(&legacy,&a));
    assert(runtime_file_open(guest,2,0)==-EROFS);
    assert(!save_umount(&a.point));
    assert(!save_terminate());
    puts("PASS: SaveData RO filesystem and icon, ABI errors, stale-temp preservation, RW remount, injected sync/rename failures");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    a, b, exe = p / "filesystem.c", p / "fixture.c", p / "readonly"
    a.write_text(clock)
    b.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(src), str(a), str(b), "-Wl,--wrap=fsync",
                    "-Wl,--wrap=rename", "-o", str(exe)], check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True)
