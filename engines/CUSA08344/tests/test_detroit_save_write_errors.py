# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the production save transaction against disk with storage errors before close."""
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
#include <limits.h>

static int write_error, pwrite_error, truncate_error, sync_error, renames;
static int zero_write, short_write, block_write;
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ready=PTHREAD_COND_INITIALIZER;
static int entered, released;
static int temp_fd(int fd) {
    char link[64],path[PATH_MAX];
    snprintf(link,sizeof(link),"/proc/self/fd/%d",fd);
    ssize_t len=readlink(link,path,sizeof(path)-1);
    if(len<0)return 0;
    path[len]=0;return strstr(path,".bbtmp")!=NULL;
}
ssize_t __real_write(int fd,const void *buffer,size_t n);
ssize_t __wrap_write(int fd,const void *buffer,size_t n){
    if(temp_fd(fd)&&n){
        if(block_write){
            pthread_mutex_lock(&gate);entered=1;pthread_cond_signal(&ready);
            while(!released)pthread_cond_wait(&ready,&gate);
            pthread_mutex_unlock(&gate);errno=EIO;return -1;
        }
        if(write_error){errno=write_error;return -1;}
        if(zero_write)return 0;
        if(short_write&&n>2)n=2;
    }
    return __real_write(fd,buffer,n);
}
ssize_t __real_pwrite(int fd,const void *buffer,size_t n,off_t offset);
ssize_t __wrap_pwrite(int fd,const void *buffer,size_t n,off_t offset){
    if(pwrite_error&&temp_fd(fd)){errno=pwrite_error;return -1;}
    return __real_pwrite(fd,buffer,n,offset);
}
int __real_ftruncate(int fd,off_t length);
int __wrap_ftruncate(int fd,off_t length){
    if(truncate_error&&temp_fd(fd)){errno=truncate_error;return -1;}
    return __real_ftruncate(fd,length);
}
int __real_truncate(const char *path,off_t length);
int __wrap_truncate(const char *path,off_t length){
    if(truncate_error&&strstr(path,".bbtmp")){errno=truncate_error;return -1;}
    return __real_truncate(path,length);
}
int __real_fsync(int fd);
int __wrap_fsync(int fd){
    if(sync_error&&temp_fd(fd)){errno=sync_error;return -1;}
    return __real_fsync(fd);
}
int __real_rename(const char *from,const char *to);
int __wrap_rename(const char *from,const char *to){
    if(strstr(from,".bbtmp"))++renames;
    return __real_rename(from,to);
}
void runtime_quit_on_open(const char *p){(void)p;}
void runtime_quit_on_save_done(void){}
void runtime_memory_pager_pin(const void *p,uint64_t n,int delta){(void)p;(void)n;(void)delta;}
void runtime_memory_io_backpressure(uint64_t n){(void)n;}
const char *runtime_thread_current_name(void){return "fixture";}
static int32_t guest_errno;
int32_t *runtime_errno(void){return &guest_errno;}
int32_t runtime_guest_errno(int n){return n;}
uintptr_t runtime_lookup(const RuntimeExport *t,size_t n,const char *name){
    for(size_t i=0;i<n;++i)if(!strcmp(t[i].name,name))return (uintptr_t)t[i].function;
    return 0;
}
static const char host[]="user/savedata/1/CUSA08344/slot/checkpoint";
static const char newhost[]="user/savedata/1/CUSA08344/slot/new";
static const char guest[]="/savedata0/checkpoint";
static const char hostdir[]="user/savedata/1/CUSA08344/slot";
static const DirName slot={.data="slot"};
static const Mount2 m={.user=1,.dir=&slot,.mode=2|MODE_CREATE2};
static void put(const char *path,const char *bytes){
    FILE *f=fopen(path,"wb");assert(f);
    assert(fwrite(bytes,1,strlen(bytes),f)==strlen(bytes));assert(!fclose(f));
}
static void expect(const char *path,const char *bytes){
    char b[32]={0};FILE *f=fopen(path,"rb");assert(f);
    assert(fread(b,1,sizeof(b),f)==strlen(bytes));assert(!memcmp(b,bytes,strlen(bytes)));assert(!fclose(f));
}
static void clean(void){
    DIR *d=opendir(hostdir);assert(d);
    for(struct dirent *e;(e=readdir(d));)assert(!strstr(e->d_name,".bbtmp"));
    closedir(d);
}
typedef int64_t (ABI *Pwrite)(int,const void*,uint64_t,int64_t);
typedef int64_t (ABI *Ftruncate)(int,int64_t);
typedef int64_t (ABI *Truncate)(const char*,int64_t);
typedef int64_t (ABI *Fsync)(int);
typedef void (ABI *Sync)(void);
static Pwrite pwrite_guest;
static Ftruncate ftruncate_guest;
static Truncate truncate_guest;
static Fsync fsync_guest;
static Sync sync_guest;
static void abort_close(int fd,int error){
    int previous=renames;
    int64_t result=runtime_file_close(fd);
    fprintf(stderr,"guest close=%lld expected=%d, renames=%d\n",
            (long long)result,-error,renames-previous);
    assert(result==-error);assert(renames==previous);
    assert(runtime_file_close(fd)==-EBADF);
    expect(host,"checkpoint");clean();
}
static int begin(void){
    int fd=(int)runtime_file_open(guest,2|0x400,0600);assert(fd>=3);
    assert(runtime_file_write(fd,"bad",3)==3);return fd;
}
static void *blocked_writer(void *arg){
    int fd=*(int*)arg;
    assert(runtime_file_write(fd,"data",4)==-EIO);return NULL;
}
int main(void){
    alarm(8);
    assert(!mkdir("game",0700));
    runtime_savedata_configure("CUSA08344");
    runtime_file_configure("game","user");
    assert(!save_initialize(NULL));
    MountResult mount_result={0};
    assert(!save_mount2(&m,&mount_result));
    put(host,"checkpoint");
    pwrite_guest=(Pwrite)runtime_file_resolve("pwrite");
    ftruncate_guest=(Ftruncate)runtime_file_resolve("ftruncate");
    truncate_guest=(Truncate)runtime_file_resolve("truncate");
    fsync_guest=(Fsync)runtime_file_resolve("fsync");
    sync_guest=(Sync)runtime_file_resolve("sync");
    assert(pwrite_guest&&ftruncate_guest&&truncate_guest&&fsync_guest&&sync_guest);

    int fd=begin();
    write_error=ENOSPC;assert(runtime_file_write(fd,"more",4)==-ENOSPC);write_error=0;
    abort_close(fd,ENOSPC);

    fd=begin();pwrite_error=EIO;
    assert(pwrite_guest(fd,"more",4,1)==-1&&guest_errno==EIO);pwrite_error=0;
    abort_close(fd,EIO);
    fd=begin();truncate_error=ENOSPC;
    assert(ftruncate_guest(fd,100)==-1&&guest_errno==ENOSPC);truncate_error=0;
    abort_close(fd,ENOSPC);
    fd=begin();truncate_error=EIO;
    assert(truncate_guest(guest,100)==-1&&guest_errno==EIO);truncate_error=0;
    abort_close(fd,EIO);
    fd=begin();sync_error=EIO;
    assert(fsync_guest(fd)==-1&&guest_errno==EIO);sync_error=0;
    abort_close(fd,EIO);
    fd=begin();sync_error=ENOSPC;sync_guest();sync_error=0;
    abort_close(fd,ENOSPC);

    fd=begin();zero_write=1;
    assert(runtime_file_write(fd,"more",4)==-EIO);zero_write=0;
    abort_close(fd,EIO);

    fd=begin();write_error=ENOSPC;
    assert(runtime_file_write(fd,"more",4)==-ENOSPC);write_error=0;
    sync_error=EIO;assert(fsync_guest(fd)==-1&&guest_errno==EIO);sync_error=0;
    assert(runtime_file_write(fd,"ok",2)==2);
    abort_close(fd,ENOSPC);

    fd=(int)runtime_file_open("/savedata0/new",2|0x200,0600);assert(fd>=3);
    write_error=EIO;assert(runtime_file_write(fd,"new",3)==-EIO);write_error=0;
    abort_close(fd,EIO);assert(access(newhost,F_OK)!=0);

    fd=begin();block_write=1;
    pthread_t thread;assert(!pthread_create(&thread,NULL,blocked_writer,&fd));
    pthread_mutex_lock(&gate);
    while(!entered)pthread_cond_wait(&ready,&gate);
    pthread_mutex_unlock(&gate);
    assert(runtime_file_close(fd)==-EBUSY);
    assert(save_umount(&mount_result.point)==ERR_BUSY);
    pthread_mutex_lock(&gate);released=1;pthread_cond_signal(&ready);pthread_mutex_unlock(&gate);
    assert(!pthread_join(thread,NULL));block_write=0;
    abort_close(fd,EIO);

    assert(!save_umount(&mount_result.point));assert(!save_mount2(&m,&mount_result));
    fd=(int)runtime_file_open(guest,2|0x400,0600);assert(fd>=3);
    write_error=EINTR;assert(runtime_file_write(fd,"retry",5)==-EINTR);
    write_error=EAGAIN;assert(runtime_file_write(fd,"retry",5)==-EAGAIN);
    write_error=0;short_write=1;assert(runtime_file_write(fd,"retry",5)==2);
    short_write=0;assert(runtime_file_write(fd,"try",3)==3);
    assert(runtime_file_write(fd,"",0)==0);
    assert(!runtime_file_close(fd));expect(host,"retry");clean();
    assert(!save_umount(&mount_result.point));assert(!save_terminate());
    puts("PASS: pre-close storage failures abort publication, first errno preserved, in-flight mutation pinned, retry and remount work");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    a, b, exe = p / "filesystem.c", p / "fixture.c", p / "write_errors"
    a.write_text(clock)
    b.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(src), str(a), str(b), "-Wl,--wrap=pwrite", "-Wl,--wrap=ftruncate", "-Wl,--wrap=truncate",
                    "-Wl,--wrap=fsync", "-Wl,--wrap=write", "-Wl,--wrap=rename",
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe)], cwd=tmp, check=True, timeout=12)
