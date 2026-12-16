# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the real file runtime with host I/O gated before its syscall."""
import os
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
runtime = r'''
#define _GNU_SOURCE
typedef struct { long long QuadPart; } LARGE_INTEGER;
static int QueryPerformanceFrequency(LARGE_INTEGER *c) { c->QuadPart=1000; return 1; }
static int QueryPerformanceCounter(LARGE_INTEGER *c) { c->QuadPart=0; return 1; }
static unsigned long GetCurrentThreadId(void) { return 0; }
#include "runtime_file.c"
'''
fixture = r'''
#define _GNU_SOURCE
#include "runtime.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum Op { READ, PREAD, SEEK, FSTAT, WRITE, PWRITE, TRUNCATE, SYNC };
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed=PTHREAD_COND_INITIALIZER;
static int entered,released,fail_read;
static _Thread_local int arrest=-1;
static void intercept(enum Op op){
    if(arrest!=(int)op)return;
    arrest=-1;
    pthread_mutex_lock(&gate);
    entered=1;pthread_cond_broadcast(&changed);
    while(!released)pthread_cond_wait(&changed,&gate);
    pthread_mutex_unlock(&gate);
}
ssize_t __real_read(int,void*,size_t);
ssize_t __wrap_read(int fd,void *b,size_t n){
    if(arrest==READ && fail_read){intercept(READ);errno=EIO;return -1;}
    intercept(READ);return __real_read(fd,b,n);
}
ssize_t __real_pread(int,void*,size_t,off_t);
ssize_t __wrap_pread(int fd,void *b,size_t n,off_t o){
    intercept(PREAD);return __real_pread(fd,b,n,o);
}
off_t __real_lseek(int,off_t,int);
off_t __wrap_lseek(int fd,off_t o,int w){
    intercept(SEEK);return __real_lseek(fd,o,w);
}
int __real_fstat(int,struct stat*);
int __wrap_fstat(int fd,struct stat *s){
    intercept(FSTAT);return __real_fstat(fd,s);
}
ssize_t __real_write(int,const void*,size_t);
ssize_t __wrap_write(int fd,const void *b,size_t n){
    intercept(WRITE);return __real_write(fd,b,n);
}
ssize_t __real_pwrite(int,const void*,size_t,off_t);
ssize_t __wrap_pwrite(int fd,const void *b,size_t n,off_t o){
    intercept(PWRITE);return __real_pwrite(fd,b,n,o);
}
int __real_ftruncate(int,off_t);
int __wrap_ftruncate(int fd,off_t n){
    intercept(TRUNCATE);return __real_ftruncate(fd,n);
}
int __real_fsync(int);
int __wrap_fsync(int fd){
    intercept(SYNC);return __real_fsync(fd);
}
void runtime_quit_on_open(const char *p){(void)p;}
void runtime_quit_on_save_done(void){}
void runtime_memory_pager_pin(const void *p,uint64_t n,int delta){
    (void)p;(void)n;
    if(fail_read && delta<0)errno=ERANGE; /* cleanup must not overwrite the read error */
}
void runtime_memory_io_backpressure(uint64_t n){(void)n;}
const char *runtime_thread_current_name(void){return "fixture";}
static _Thread_local int32_t guest_errno;
int32_t *runtime_errno(void){return &guest_errno;}
int32_t runtime_guest_errno(int e){return e;}
uintptr_t runtime_lookup(const RuntimeExport *t,size_t n,const char *name){
    for(size_t i=0;i<n;++i)if(!strcmp(t[i].name,name))return (uintptr_t)t[i].function;
    return 0;
}
static void put(const char *p,const char *v){
    FILE *f=fopen(p,"wb");assert(f);
    assert(fwrite(v,1,strlen(v),f)==strlen(v));assert(!fclose(f));
}
static void expect(const char *p,const char *v){
    char b[32]={0};FILE *f=fopen(p,"rb");assert(f);
    assert(fread(b,1,sizeof(b),f)==strlen(v));assert(!memcmp(b,v,strlen(v)));assert(!fclose(f));
}
typedef int64_t (ABI *Pwrite)(int,const void*,uint64_t,int64_t);
typedef int64_t (ABI *Truncate)(int,int64_t);
typedef int64_t (ABI *Sync)(int);
static Pwrite pwrite_guest;
static Truncate truncate_guest;
static Sync sync_guest;
struct Call {int fd;enum Op op;int64_t result;int error;char bytes[8];_Alignas(8) unsigned char stat[120];};
static void *worker(void *arg){
    struct Call *c=arg;arrest=c->op;
    switch(c->op){
    case READ:c->result=runtime_file_read(c->fd,c->bytes,4);break;
    case PREAD:c->result=runtime_file_pread(c->fd,c->bytes,4,0);break;
    case SEEK:c->result=runtime_file_lseek(c->fd,2,SEEK_SET);break;
    case FSTAT:c->result=runtime_file_fstat(c->fd,c->stat);break;
    case WRITE:c->result=runtime_file_write(c->fd,"edit",4);break;
    case PWRITE:c->result=pwrite_guest(c->fd,"edit",4,0);break;
    case TRUNCATE:c->result=truncate_guest(c->fd,2);break;
    case SYNC:c->result=sync_guest(c->fd);break;
    }
    c->error=guest_errno;
    return NULL;
}
static void setup(void){
    assert(!mkdir("game",0700));assert(!mkdir("save",0700));
    runtime_file_configure("game","user");
    assert(!runtime_file_mount_mode("/savedata0","save",0));
    put("save/original","original");put("save/decoy","decoy-data");
    put("user/data/original","original");put("user/data/decoy","decoy-data");
    pwrite_guest=(Pwrite)runtime_file_resolve("pwrite");
    truncate_guest=(Truncate)runtime_file_resolve("ftruncate");
    sync_guest=(Sync)runtime_file_resolve("fsync");
    assert(pwrite_guest&&truncate_guest&&sync_guest);
}
static void race(enum Op op,int staging,int failure){
    const int save=op<=FSTAT;
    const char *dir=save?"/savedata0":"/data";
    const char *orig=save?"/savedata0/original":"/data/original";
    const char *decoy=save?"/savedata0/decoy":"/data/decoy";
    const char *orig_host=save?"save/original":"user/data/original";
    const char *decoy_host=save?"save/decoy":"user/data/decoy";
    int fd=(int)runtime_file_open(orig,(staging||!save)?2:0,0600);assert(fd>=3);
    if(staging){assert(runtime_file_write(fd,"edit",4)==4);assert(runtime_file_lseek(fd,0,SEEK_SET)==0);}
    fail_read=failure;
    struct Call c={.fd=fd,.op=op};
    pthread_t t;assert(!pthread_create(&t,NULL,worker,&c));
    pthread_mutex_lock(&gate);while(!entered)pthread_cond_wait(&changed,&gate);pthread_mutex_unlock(&gate);
    const int64_t closed=runtime_file_close(fd);
    int other=-1,unmounted=-1;
    if(save)unmounted=runtime_file_unmount(dir);
    if(closed==0){
        if(save && unmounted==0)assert(!runtime_file_mount_mode(dir,"save",0));
        /* On the old implementation guest and host slots can both be reused
           before the suspended syscall executes, including writes. */
        other=(int)runtime_file_open(decoy,save?0:2,0600);assert(other==fd);
    }
    pthread_mutex_lock(&gate);released=1;pthread_cond_broadcast(&changed);pthread_mutex_unlock(&gate);
    assert(!pthread_join(t,NULL));
    /* GuestStat FreeBSD ABI size field is at byte 72. */
    int64_t stat_size=0;memcpy(&stat_size,c.stat+72,sizeof(stat_size));
    fprintf(stderr,"op=%d close=%lld unmount=%d result=%lld bytes=%.4s stat_size=%lld\n",
            op,(long long)closed,unmounted,(long long)c.result,c.bytes,(long long)stat_size);
    if(other>=0 && !save){
        char b[32]={0};FILE *f=fopen(decoy_host,"rb");assert(f);
        size_t n=fread(b,1,sizeof(b)-1,f);fclose(f);
        fprintf(stderr,"decoy bytes after recycled descriptor: %zu '%s'\n",n,b);
    }
    assert(closed==-EBUSY);
    if(save)assert(unmounted==EBUSY);
    assert(other==-1);
    if(op==READ||op==PREAD){
        if(failure)assert(c.result==-EIO);
        else assert(c.result==4 && !memcmp(c.bytes,staging?"edit":"orig",4));
    }else if(op==SEEK)assert(c.result==2 && runtime_file_lseek(fd,0,SEEK_CUR)==2);
    else if(op==FSTAT)assert(c.result==0 && stat_size==8);
    else if(op==WRITE||op==PWRITE)assert(c.result==4);
    else assert(c.result==0);
    assert(!runtime_file_close(fd));
    assert(runtime_file_close(fd)==-EBADF);
    if(save){assert(!runtime_file_unmount(dir));assert(!runtime_file_mount_mode(dir,"save",0));}
    expect(orig_host,staging||op==WRITE||op==PWRITE?"editinal":op==TRUNCATE?"or":"original");
    expect(decoy_host,"decoy-data");
    other=(int)runtime_file_open(decoy,0,0);assert(other==fd);
    char b[8]={0};assert(runtime_file_read(other,b,5)==5&&!memcmp(b,"decoy",5));
    assert(!runtime_file_close(other));
    if(save)assert(!runtime_file_unmount(dir));
}
static void directory_and_invalid(void){
    assert(!runtime_file_unmount("/savedata0"));
    assert(!runtime_file_mount_mode("/savedata0","save",1));
    int fd=(int)runtime_file_open("/savedata0",0x20000,0);assert(fd>=3);
    _Alignas(8) unsigned char st[120]={0};
    assert(runtime_file_fstat(fd,NULL)==-EFAULT);
    assert(!runtime_file_fstat(fd,st));
    assert(runtime_file_lseek(fd,0,SEEK_CUR)==-EINVAL);
    char a[512],b[512];int64_t base=-1;
    int64_t count=runtime_file_getdents(fd,a,sizeof(a),&base);
    assert(count>0 && base==0);
    assert(runtime_file_getdents(fd,b,sizeof(b),&base)==0 && base>0);
    assert(runtime_file_lseek(fd,0,SEEK_SET)==0);
    assert(runtime_file_getdents(fd,b,sizeof(b),&base)==count && base==0);
    assert(!memcmp(a,b,(size_t)count));
    assert(!runtime_file_close(fd));
    assert(runtime_file_lseek(fd,0,SEEK_SET)==-EBADF);
    assert(runtime_file_fstat(fd,st)==-EBADF);
    assert(!runtime_file_unmount("/savedata0"));
}
int main(int argc,char **argv){
    alarm(8);assert(argc==2);setup();
    int c=atoi(argv[1]);
    if(c<8)race((enum Op)c,0,0);
    else if(c<10)race(READ,1,c==9);
    else directory_and_invalid();
    return 0;
}
'''
names = ["read", "pread", "seek", "fstat", "nontransactional write", "nontransactional pwrite",
         "nontransactional truncate", "nontransactional fsync", "staged read", "staged read error", "directory cursor and invalid arguments"]
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    a, b, exe = p / "filesystem.c", p / "fixture.c", p / "fd_lifetime"
    a.write_text(runtime)
    b.write_text(fixture)
    wraps = ["read","pread","lseek","fstat","write","pwrite","ftruncate","fsync"]
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-pthread","-I",str(src),str(a),str(b),
                    *["-Wl,--wrap="+w for w in wraps],"-o",str(exe)],check=True)
    failures=[]
    for i,name in enumerate(names):
        with tempfile.TemporaryDirectory(dir=tmp) as case:
            r=subprocess.run([str(exe),str(i)],cwd=case,capture_output=True,text=True,timeout=10)
            print(f"{name}: {'PASS' if r.returncode==0 else 'FAIL'}\n{r.stderr}",end="")
            if r.returncode:failures.append(name)
    if failures:raise SystemExit("regressions: "+", ".join(failures))
