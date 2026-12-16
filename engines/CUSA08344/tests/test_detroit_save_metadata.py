# SPDX-License-Identifier: GPL-2.0-or-later
"""Native regression for save icon replacement and mounted-save deletion."""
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
#include <errno.h>
#include <sys/stat.h>
#include <pthread.h>
#include <assert.h>
#define ABI
#define ERR_PARAMETER ((int32_t)0x809F0000)
#define ERR_INTERNAL ((int32_t)0x809F000B)
#define ERR_NOT_INITIALIZED (-2)
#define ERR_NOT_MOUNTED (-3)
#define ERR_BAD_MOUNTED (-4)
#define ERR_NOT_FOUND (-5)
#define SLOTS 2
typedef struct { const void *buffer; uint64_t buffer_size,data_size; uint8_t reserved[32]; } Icon;
typedef struct { char data[32]; } DirName;
typedef struct { char data[10]; } TitleId;
typedef struct { char data[16]; } MountPoint;
typedef struct { int32_t user;const TitleId *title;const DirName *dir; } Delete;
static int initialized=1;
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static struct { int used,read_only;char host[700],meta[700]; } slots[SLOTS];
static int pins,fail_flush,fail_rename,fail_remove;
static int save_flush(FILE *f){return fail_flush?-1:fflush(f);}
static void runtime_memory_pager_pin(const void *p,uint64_t n,int delta){(void)p;(void)n;pins+=delta;}
static int replace_file(const char *a,const char *b){return fail_rename?-1:rename(a,b);}
#define rename replace_file
static void root(int32_t user,const char *title,char *out,size_t size){snprintf(out,size,"%d/%s",user,title?title:"CUSA08344");}
static void remove_tree(const char *path){if(!fail_remove)rmdir(path);}
static int slot_of(const MountPoint *p){return p&&slots[0].used?0:-1;}
'''
body=r'''
static void expect_icon(const char *bytes,size_t n){
    char got[32]={0};FILE *f=fopen("icon0.png","rb");assert(f);
    assert(fread(got,1,sizeof(got),f)==n);assert(!memcmp(got,bytes,n));assert(!fclose(f));
    assert(!pins && access("icon0.png.tmp",F_OK)!=0);
}
int main(void){
    FILE *f=fopen("icon0.png","wb");assert(f);assert(fwrite("original",1,8,f)==8);assert(!fclose(f));
    Icon icon={.buffer="newTAIL",.buffer_size=7,.data_size=3};
    fail_flush=1;assert(write_icon_locked(".",&icon)==ERR_INTERNAL);expect_icon("original",8);fail_flush=0;
    fail_rename=1;assert(write_icon_locked(".",&icon)==ERR_INTERNAL);expect_icon("original",8);fail_rename=0;
    icon.data_size=8;assert(write_icon_locked(".",&icon)==ERR_PARAMETER);expect_icon("original",8);
    icon.data_size=3;assert(write_icon_locked(".",&icon)==0);expect_icon("new",3);
    assert(!mkdir("1",0700));assert(!mkdir("1/CUSA08344",0700));assert(!mkdir("1/CUSA08344/slot",0700));assert(!mkdir("1/CUSA08344/slot.sce_sys",0700));
    DirName dir={.data="slot"};Delete d={.user=1,.dir=&dir};
    slots[0].used=1;strcpy(slots[0].host,"1/CUSA08344/slot");
    assert(save_delete(&d)==ERR_BAD_MOUNTED);assert(!access(slots[0].host,F_OK));
    slots[0].used=0;fail_remove=1;assert(save_delete(&d)==ERR_INTERNAL);assert(!access(slots[0].host,F_OK));fail_remove=0;
    TitleId bad={.data="../bad"};d.title=&bad;assert(save_delete(&d)==ERR_PARAMETER);d.title=NULL;
    assert(save_delete(&d)==0);assert(access(slots[0].host,F_OK)!=0);assert(save_delete(&d)==ERR_NOT_FOUND);
    puts("PASS: icon bounds, short payload, failed flush/rename, mounted delete and deletion error");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);c=p/'metadata.c';exe=p/'metadata'
    c.write_text(pre+part('static int valid_name(', '/* Called under the savedata lock.')+part('static int icon_valid(', '/* SQL-LIKE')+body)
    subprocess.run([os.environ.get('CC','cc'),'-std=c11','-pthread',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],cwd=tmp,check=True)
