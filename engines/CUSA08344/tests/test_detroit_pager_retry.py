# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real retry state and four-piece allocation rollback helpers."""
from pathlib import Path
import os
import subprocess
import tempfile

s=(Path(__file__).resolve().parents[1]/'src/tlou194_uwp_memory.c').read_text()
a=s.index('static void *pager_alloc_back(')
b=s.index('static int pager_page_in_private(',a)
helpers=s[a:b]
pre=r'''
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#define PRIVATE_CHUNK 65536
#define SMALL_CHUNK 16384
#define MEM_RESERVE 1
#define MEM_COMMIT 2
#define MEM_REPLACE_PLACEHOLDER 4
#define MEM_RELEASE 8
#define MEM_PRESERVE_PLACEHOLDER 16
#define PG_SWEPT 1
#define PG_EVICTING 2
#define PG_EVICTED 3
typedef unsigned long DWORD;
typedef struct { unsigned state, group4, slot; } PagerEntry;
static unsigned allocs, frees, fail_at, fail_free, error;
static unsigned restored, touched;
static jmp_buf fatal;
static void win_fail(const char *what,uintptr_t address,uint64_t size) {
    (void)what;(void)address;(void)size;longjmp(fatal,1);
}
static DWORD GetLastError(void){return error;}
static void SetLastError(DWORD e){error=e;}
static void *VirtualAlloc2(void *p,void *at,size_t size,DWORD flags,DWORD prot,void *params,int n){
    (void)p;(void)size;(void)flags;(void)prot;(void)params;(void)n;
    if(++allocs==fail_at){error=1455;return NULL;}return at;
}
static int VirtualFree(void *at,size_t size,DWORD flags){
    assert((uintptr_t)at==0x10000+frees*SMALL_CHUNK);
    assert(size==SMALL_CHUNK && flags==(MEM_RELEASE|MEM_PRESERVE_PLACEHOLDER));
    ++frees;error=99;return !fail_free;
}
static void pager_restore(uintptr_t chunk,PagerEntry *e){
    assert(chunk==0x10000);assert(e->state==PG_SWEPT||e->state==PG_EVICTING);
    ++restored;e->state=0;
}
static unsigned pager_touched;
static unsigned _InterlockedExchangeAdd64(unsigned *p,unsigned v){unsigned old=*p;*p+=v;return old;}
'''
body=r'''
int main(void){
    PagerEntry e={.state=PG_EVICTED,.group4=1,.slot=17};
    assert(!pager_retry_resident(0x10000,&e)&&e.slot==17&&!restored);
    e.state=0;assert(pager_retry_resident(0x10000,&e)&&!restored);
    e.state=PG_SWEPT;assert(pager_retry_resident(0x10000,&e)&&e.state==0&&restored==1);
    e.state=PG_EVICTING;assert(pager_retry_resident(0x10000,&e)&&e.state==0&&restored==2&&pager_touched==2);
    e.state=PG_EVICTED;e.slot=23;assert(!pager_retry_resident(0x10000,&e)&&e.slot==23);
    for(unsigned k=1;k<=4;k++){
        allocs=frees=0;fail_at=k;
        assert(!pager_alloc_back(0x10000,&e,0)&&frees==k-1&&error==1455);
    }
    allocs=frees=0;fail_at=0;assert(pager_alloc_back(0x10000,&e,0)==(void*)0x10000&&allocs==4&&!frees);
    allocs=frees=0;fail_at=3;fail_free=1;
    if(!setjmp(fatal)){pager_alloc_back(0x10000,&e,0);assert(!"rollback failure must not allow retry");}
    assert(frees==1);
    puts("PASS: resident/swept/evicting/re-evicted retry and partial allocation rollback");
}
'''
# Ensure the tested helper is actually called after the unlocked interval and
# that the shared fill buffer is invalidated before retrying the current slot.
retry=s[b:s.index('pager_filling=1;',b)]
assert retry.index('pager_take();')<retry.index('pager_retry_resident(chunk,e)')<retry.index('filled=0; /* another page-in')
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);c=p/'retry.c';exe=p/'retry'
    c.write_text(pre+helpers+body)
    subprocess.run([os.environ.get('CC','cc'),'-std=c11',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)

# Grouped allocations must bypass section views even when explicitly enabled.
pagein=s[s.index('static int pager_page_in(uintptr_t chunk, PagerEntry *e) {'):]
assert pagein.index('if (!views || e->group4) return pager_page_in_private(chunk,e,began);') < pagein.index('CreateFileMapping2(')
assert 'for (int k=0;k<4;++k)' in helpers
print('PASS: four-piece page-in uses the tested private allocator even with section views enabled')
