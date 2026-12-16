# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the production save transaction against disk with delayed close errors."""
import os
from pathlib import Path
import subprocess
import sys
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

static int fail_temp_close, fail_source_close, fail_sync, fail_zero_write;
static int retry_copy, close_faults, zero_writes, renames;
static int is_temp(int fd) {
    char link[64],path[PATH_MAX];
    snprintf(link,sizeof(link),"/proc/self/fd/%d",fd);
    ssize_t len=readlink(link,path,sizeof(path)-1);
    if(len<0)return 0;
    path[len]=0;return strstr(path,".bbtmp")!=NULL;
}
static int is_source(int fd) {
    char link[64],path[PATH_MAX];
    snprintf(link,sizeof(link),"/proc/self/fd/%d",fd);
    ssize_t len=readlink(link,path,sizeof(path)-1);
    if(len<0)return 0;
    path[len]=0;
    const char *tail=strrchr(path,'/');
    return tail&&!strcmp(tail,"/checkpoint");
}
int __real_close(int fd);
int __wrap_close(int fd) {
    int error=is_temp(fd)?fail_temp_close:is_source(fd)?fail_source_close:0;
    int r=__real_close(fd);
    /* Simulate delayed host writeback failure: fd actually closes. A retry
       could close an unrelated reused descriptor and must not be attempted. */
    if(!r&&error){++close_faults;errno=error;return -1;}
    return r;
}
int __real_fsync(int fd);
int __wrap_fsync(int fd){
    if(fail_sync&&is_temp(fd)){errno=fail_sync;return -1;}
    return __real_fsync(fd);
}
ssize_t __real_write(int fd,const void *buffer,size_t count);
ssize_t __wrap_write(int fd,const void *buffer,size_t count){
    if(is_temp(fd)&&count){
        if(fail_zero_write){++zero_writes;return 0;}
        if(retry_copy==1){++retry_copy;errno=EINTR;return -1;}
        if(retry_copy==2){++retry_copy;return __real_write(fd,buffer,count>2?2:count);}
    }
    return __real_write(fd,buffer,count);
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
static void final_failure(int error,int sync_error){
    int fd=(int)runtime_file_open(guest,2|0x400,0600);assert(fd>=3);
    assert(runtime_file_write(fd,"new",3)==3);
    int prev_faults=close_faults,prev_renames=renames;
    fail_temp_close=error;fail_sync=sync_error;
    int64_t result=runtime_file_close(fd);
    fail_temp_close=fail_sync=0;
    fprintf(stderr,"injected close=%d sync=%d, guest close=%lld, renames=%d\n",
            error,sync_error,(long long)result,renames-prev_renames);
    assert(close_faults==prev_faults+1);
    assert(result==-(sync_error?sync_error:error));
    assert(renames==prev_renames);
    assert(runtime_file_close(fd)==-EBADF);
    expect(host,"checkpoint");clean();
}
int main(int argc,char **argv){
    alarm(8);
    assert(!mkdir("game",0700));
    runtime_savedata_configure("CUSA08344");
    runtime_file_configure("game","user");
    assert(!save_initialize(NULL));
    MountResult mount_result={0};
    assert(!save_mount2(&m,&mount_result));
    put(host,"checkpoint");

    /* Narrow baseline repro cases can be run individually. */
    if(argc>1&&strcmp(argv[1],"staging")==0){
        fail_temp_close=EIO;
        int64_t r=runtime_file_open(guest,2,0600);
        fprintf(stderr,"injected staging close, guest open=%lld\n",(long long)r);
        assert(r==-EIO);
        return 0;
    }
    if(argc>1&&strcmp(argv[1],"zero")==0){
        fail_zero_write=1;
        assert(runtime_file_open(guest,2,0600)==-EIO);
        return 0;
    }

    final_failure(EIO,0);          /* successful fsync, failed close */
    final_failure(ENOSPC,EIO);     /* preserve earlier failure */
    final_failure(ENOSPC,0);       /* delayed disk-full */

    /* Failed closure of staging copy must not return a guest descriptor. */
    fail_temp_close=EIO;int previous=close_faults;
    assert(runtime_file_open(guest,2,0600)==-EIO);
    assert(close_faults==previous+1);fail_temp_close=0;
    expect(host,"checkpoint");clean();
    fail_source_close=EIO;previous=close_faults;
    assert(runtime_file_open(guest,2,0600)==-EIO);
    assert(close_faults==previous+1);fail_source_close=0;
    expect(host,"checkpoint");clean();
    fail_source_close=ENOSPC;fail_temp_close=EIO;previous=close_faults;
    assert(runtime_file_open(guest,2,0600)==-ENOSPC);
    assert(close_faults==previous+2);fail_source_close=fail_temp_close=0;
    expect(host,"checkpoint");clean();
    fail_temp_close=EIO;previous=close_faults;
    assert(runtime_file_open("/savedata0/new",2|0x200,0600)==-EIO);
    assert(close_faults==previous+1);fail_temp_close=0;
    assert(access(newhost,F_OK)!=0);clean();

    fail_zero_write=1;
    assert(runtime_file_open(guest,2,0600)==-EIO);
    assert(zero_writes==1);fail_zero_write=0;
    expect(host,"checkpoint");clean();

    /* EINTR and positive partial progress are still legitimately retried. */
    retry_copy=1;
    int fd=(int)runtime_file_open(guest,2,0600);assert(fd>=3);
    assert(retry_copy==3);retry_copy=0;
    char buf[32]={0};assert(runtime_file_read(fd,buf,sizeof(buf))==10);
    assert(!memcmp(buf,"checkpoint",10));
    fail_temp_close=EIO;
    assert(runtime_file_close(fd)==-EIO);fail_temp_close=0;
    expect(host,"checkpoint");clean();

    /* A failed dirty close must not publish a newly created file either. */
    fd=(int)runtime_file_open("/savedata0/new",2|0x200,0600);assert(fd>=3);
    assert(runtime_file_write(fd,"new",3)==3);
    fail_temp_close=EIO;assert(runtime_file_close(fd)==-EIO);fail_temp_close=0;
    assert(access(newhost,F_OK)!=0);clean();

    /* Unmount succeeds after all failure paths, so no references leaked. */
    assert(!save_umount(&mount_result.point));
    assert(!save_mount2(&m,&mount_result));
    fd=(int)runtime_file_open(guest,2|0x400,0600);assert(fd>=3);
    assert(runtime_file_write(fd,"success",7)==7);
    assert(!runtime_file_close(fd));expect(host,"success");clean();
    assert(!save_umount(&mount_result.point));assert(!save_terminate());
    puts("PASS: delayed close errors preserve checkpoint, staging close and zero progress abort, partial/EINTR retry, first errno, new file not published, remount/recovery");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    a, b, exe = p / "filesystem.c", p / "fixture.c", p / "close_errors"
    a.write_text(clock)
    b.write_text(fixture)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-pthread",
                    "-I", str(src), str(a), str(b), "-Wl,--wrap=close",
                    "-Wl,--wrap=fsync", "-Wl,--wrap=write", "-Wl,--wrap=rename",
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe), *sys.argv[1:]], cwd=tmp, check=True, timeout=12)
