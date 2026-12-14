# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the actual SaveDataMemory transaction with injected flush/rename errors."""
import os
from pathlib import Path
import subprocess
import tempfile

src=(Path(__file__).resolve().parents[1]/'src/runtime_savedata.c').read_text()
def part(a,b):
    return src[src.index(a):src.index(b,src.index(a))]
pre=r'''
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <assert.h>
#define ERR_MEMORY_NOT_READY ((int32_t)0x809F0012)
#define ERR_PARAMETER ((int32_t)0x809F0000)
#define ERR_INTERNAL ((int32_t)0x809F000B)
static char memory_path[720]="memory.dat";
static uint64_t memory_size=8;
static int32_t memory_user=1;
static size_t memory_writes;
static int pins, fail_flush, fail_rename;
static void runtime_memory_pager_pin(const void *p,uint64_t n,int delta){(void)p;(void)n;pins+=delta;}
static int save_flush(FILE *f){return fail_flush?-1:fflush(f);}
static int save_seek(FILE *f,int64_t offset,int whence){return fseeko(f,offset,whence);}
static int replace_file(const char *a,const char *b){return fail_rename?-1:rename(a,b);}
#define rename replace_file
'''
body=r'''
static void expect(const char *bytes){
    char out[12]={0};FILE *f=fopen(memory_path,"rb");assert(f);
    assert(fread(out,1,sizeof(out),f)==10);assert(!memcmp(out,bytes,10));assert(!fclose(f));
    assert(pins==0);assert(access("memory.dat.write.tmp",F_OK)!=0);
}
int main(void){
    FILE *f=fopen(memory_path,"wb");assert(f);assert(fwrite("abcdefghXY",1,10,f)==10);assert(!fclose(f));
    MemoryData2 ranges[2]={{.buf="12",.size=2,.offset=1},{.buf="34",.size=2,.offset=7}};
    assert(memory_write_batch_locked(1,ranges,2)==ERR_PARAMETER);
    expect("abcdefghXY");assert(!memory_writes);
    ranges[1].offset=5;
    assert(memory_write_batch_locked(2,ranges,2)==ERR_MEMORY_NOT_READY);
    expect("abcdefghXY");
    fail_flush=1;assert(memory_write_batch_locked(1,ranges,2)==ERR_INTERNAL);
    expect("abcdefghXY");fail_flush=0;
    fail_rename=1;assert(memory_write_batch_locked(1,ranges,2)==ERR_INTERNAL);
    expect("abcdefghXY");fail_rename=0;
    assert(memory_write_batch_locked(1,ranges,2)==0);
    expect("a12de34hXY");assert(memory_writes==1);
    ranges[0].size=0;assert(memory_write_batch_locked(1,ranges,1)==0);
    expect("a12de34hXY");assert(memory_writes==1);
    puts("PASS: bounds, user isolation, flush/rename failure, atomic multi-range commit, retained tail");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);c=p/'save.c';exe=p/'save'
    c.write_text(pre+part('typedef struct { void *buf; uint64_t size; int64_t offset;', 'static int32_t memory_io(')+body)
    subprocess.run([os.environ.get('CC','cc'),'-std=c11',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],cwd=tmp,check=True)
