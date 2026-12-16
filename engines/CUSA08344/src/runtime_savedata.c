/* libSceSaveData on host directories:
 *   <user>/savedata/<user id>/<title id>/<dir name>/        files the game writes
 *   <user>/savedata/<user id>/<title id>/<dir name>.sce_sys/ param.bin, icon0.png
 *   <user>/savedata/<user id>/<title id>.memory/memory.dat  SaveDataMemory
 * A mounted directory appears to the guest as /savedata0../savedata15.
 * Metadata lives beside the directory so the guest's own files are untouched. */
#define _GNU_SOURCE
#include "runtime.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <time.h>
#include <dirent.h>
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <ftw.h>
#endif
/* The pager (tlou194_uwp_memory.c) leaves a buffer alone while the system reads or writes it. */
void runtime_memory_pager_pin(const void *buffer, uint64_t size, int delta);

#define ERR_PARAMETER ((int32_t)0x809F0000)
#define ERR_NOT_INITIALIZED ((int32_t)0x809F0001)
#define ERR_BUSY ((int32_t)0x809F0003)
#define ERR_NOT_MOUNTED ((int32_t)0x809F0004)
#define ERR_EXISTS ((int32_t)0x809F0007)
#define ERR_NOT_FOUND ((int32_t)0x809F0008)
#define ERR_INTERNAL ((int32_t)0x809F000B)
#define ERR_MOUNT_FULL ((int32_t)0x809F000C)
#define ERR_BAD_MOUNTED ((int32_t)0x809F000D)
#define ERR_INVALID_USER ((int32_t)0x809F0011)
#define ERR_MEMORY_NOT_READY ((int32_t)0x809F0012)
#define MODE_RDONLY 1
#define MODE_CREATE 4
#define MODE_COPY_ICON 16
#define MODE_CREATE2 32
#define SLOTS 16

typedef struct { char data[10]; char pad[6]; } TitleId;
typedef struct { char data[32]; } DirName;
typedef struct { char data[16]; } MountPoint;
typedef struct {
    char title[128], subtitle[128], detail[1024];
    uint32_t user_param; int32_t pad;
    int64_t mtime;
    uint8_t reserved[32];
} Param;
typedef struct { int32_t user; int32_t pad; const TitleId *title; const DirName *dir; const void *fingerprint;
                 uint64_t blocks; uint32_t mode; uint8_t reserved[32]; } Mount1;
typedef struct { int32_t user; int32_t pad; const DirName *dir; uint64_t blocks; uint32_t mode;
                 uint8_t reserved[32]; int32_t pad2; } Mount2;
typedef struct { MountPoint point; uint64_t required_blocks; uint32_t unused, status; uint8_t reserved[28]; int32_t pad; } MountResult;
typedef struct { int32_t user; int32_t pad; const TitleId *title; const DirName *dir; uint32_t unused;
                 uint8_t reserved[32]; int32_t pad2; } Delete;
typedef struct { int32_t user; int32_t pad; const TitleId *title; const DirName *dir; uint32_t key, order;
                 uint8_t reserved[32]; } SearchCond;
typedef struct { uint64_t blocks, free_blocks; uint8_t reserved[32]; } SearchInfo;
typedef struct { uint32_t hits; int32_t pad; DirName *names; uint32_t names_capacity, set_count;
                 Param *params; SearchInfo *infos; uint8_t reserved[12]; int32_t pad2; } SearchResult;
typedef struct { const void *buffer; uint64_t buffer_size, data_size; uint8_t reserved[32]; } Icon;
_Static_assert(sizeof(Param)==1328,"OrbisSaveDataParam layout");
_Static_assert(sizeof(Mount1)==80 && sizeof(Mount2)==64,"OrbisSaveDataMount layouts");
_Static_assert(sizeof(MountResult)==64,"OrbisSaveDataMountResult layout");
_Static_assert(sizeof(SearchCond)==64 && sizeof(SearchResult)==56,"dir name search layouts");

static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
/* Fast API prechecks may run on guest threads before taking lock. Recheck
 * under lock before changing any mount or memory state. */
static _Atomic int initialized;
static char title_id[16]="UNKNOWN";
static struct { int used, read_only; char host[700], meta[700]; } slots[SLOTS];
static char memory_path[720];
static uint64_t memory_size;
static int32_t memory_user=-1;
static char memory_meta[640];
static size_t mounts_done, memory_writes;

/* Bloodborne "sound hack" (rainvmaker, from the Diegolix29 shadPS4 fork): the game data
 * save carries a flag at 0x204E of userdata0010; with it clear, parts of the game's audio
 * (e.g. the player's weapon sounds) never play. It is set before the game reads the save.
 * BB_SOUND_HACK=0 leaves saves untouched. */
static void bloodborne_sound_hack(void) {
    static const char *const ids[]={"CUSA00207","CUSA00208","CUSA00299","CUSA00900","CUSA01363","CUSA03014","CUSA03023","CUSA03173","CUSA03179"};
    const char *env=getenv("BB_SOUND_HACK");
    if (env && env[0]=='0') return;
    int bloodborne=0;
    for (size_t i=0;i<sizeof(ids)/sizeof(*ids);++i) if (!strcmp(title_id,ids[i])) bloodborne=1;
    if (!bloodborne) return;
    char users[700];
    snprintf(users,sizeof(users),"%s/savedata",runtime_file_user_dir());
    DIR *dir=opendir(users);
    if (!dir) return;
    for (struct dirent *e; (e=readdir(dir));) {
        if (e->d_name[0]=='.') continue;
        char path[1100];
        snprintf(path,sizeof(path),"%s/%s/%s/SPRJ0005/userdata0010",users,e->d_name,title_id);
        FILE *f=fopen(path,"r+b");
        if (!f) continue;
        int old=fseek(f,0x204E,SEEK_SET) ? EOF : fgetc(f);
        if (old!=EOF && old!=1 && !fseek(f,0x204E,SEEK_SET)) {
            fputc(1,f);
            printf("Runtime: Bloodborne sound flag set in %s (was %d)\n",path,old);
        }
        fclose(f);
    }
    closedir(dir);
}
void runtime_savedata_configure(const char *title) {
    if (title && *title) snprintf(title_id,sizeof(title_id),"%s",title);
    bloodborne_sound_hack();
}

static int make_dirs(const char *path) {
    char buffer[700];
    snprintf(buffer,sizeof(buffer),"%s",path);
    for (char *p=buffer+1;*p;++p) if (*p=='/') { *p=0; mkdir(buffer,0755); *p='/'; }
    return mkdir(buffer,0755) && errno!=EEXIST ? -1 : 0;
}
static void root(int32_t user, const char *title, char *out, size_t size) {
    snprintf(out,size,"%s/savedata/%d/%s",runtime_file_user_dir(),user,title && *title ? title : title_id);
}
static int valid_name(const char *name, size_t max) {
    size_t n=strnlen(name,max);
    if (!n || n==max) return 0;
    for (size_t i=0;i<n;++i) if (name[i]=='/' || name[i]=='\\' || (name[i]=='.' && (i==0 || name[i-1]=='.'))) return 0;
    return 1;
}
/* Called under the savedata lock. Do not destroy the old metadata until
 * the replacement has been written and flushed successfully. */
static int save_flush(FILE *f) {
    return fflush(f)==0 && fsync(fileno(f))==0 ? 0 : -1;
}
static int save_seek(FILE *f,int64_t offset,int whence) {
#ifdef _WIN32
    return _fseeki64(f,offset,whence);
#else
    if ((int64_t)(off_t)offset!=offset) return -1;
    return fseeko(f,(off_t)offset,whence);
#endif
}
static int64_t save_tell(FILE *f) {
#ifdef _WIN32
    return _ftelli64(f);
#else
    return ftello(f);
#endif
}
static int write_param(const char *meta, const Param *p) {
    char path[768],temp[784];
    int n=snprintf(path,sizeof(path),"%s/param.bin",meta);
    if(n<0||(size_t)n>=sizeof(path))return -1;
    n=snprintf(temp,sizeof(temp),"%s.tmp",path);
    if(n<0||(size_t)n>=sizeof(temp))return -1;
    FILE *f=fopen(temp,"wb");
    if(!f)return -1;
    Param copy=*p;copy.mtime=time(NULL);
    int failed=fwrite(&copy,sizeof(copy),1,f)!=1||save_flush(f);
    if(fclose(f))failed=1;
    if(!failed){
#ifdef _WIN32
        if(!MoveFileExA(temp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))failed=1;
#else
        if(rename(temp,path))failed=1;
#endif
    }
    if(failed){remove(temp);return -1;}
    return 0;
}
static int read_param(const char *meta, Param *p) {
    char path[700]; snprintf(path,sizeof(path),"%s/param.bin",meta);
    memset(p,0,sizeof(*p));
    FILE *f=fopen(path,"rb");
    if (!f) return -1;
    size_t n=fread(p,sizeof(*p),1,f); fclose(f);
    struct stat st;
    if (!stat(path,&st)) p->mtime=st.st_mtime;
    return n==1 ? 0 : -1;
}
int runtime_savedata_load_info(int32_t user,const char *title,const char *directory,void *out,size_t size) {
    if (user<0 || !directory || !out || size!=sizeof(Param) || !valid_name(directory,32) ||
        (title && *title && !valid_name(title,10))) return -1;
    char base[600],meta[680];
    pthread_mutex_lock(&lock);
    root(user,title,base,sizeof(base));
    int length=snprintf(meta,sizeof(meta),"%s/%s.sce_sys",base,directory);
    Param info;
    int result=length<0 || (size_t)length>=sizeof(meta) ? -1 : read_param(meta,&info);
    if (!result) memcpy(out,&info,sizeof(info));
    pthread_mutex_unlock(&lock);
    return result;
}
#ifdef _WIN32
static void remove_tree(const char *path) { compat_remove_tree(path); }
#else
static int remove_entry(const char *path, const struct stat *st, int flag, struct FTW *ftw) {
    (void)st; (void)flag; (void)ftw; return remove(path);
}
static void remove_tree(const char *path) { nftw(path,remove_entry,16,FTW_DEPTH|FTW_PHYS); }
#endif

static ABI int32_t save_initialize(const void *param) {
    (void)param;
    pthread_mutex_lock(&lock);
    initialized=1;
    pthread_mutex_unlock(&lock);
    return 0;
}
static ABI int32_t save_terminate(void) {
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    /* Modern firmware (>= 4.00) returns BUSY while a mount remains active.
     * Never orphan a guest mount or silently discard a mounted checkpoint.
     * Reference: shadPS4 cf3bb346, savedata.cpp / sceSaveDataTerminate. */
    for (int i=0;i<SLOTS;++i) {
        if (slots[i].used) { pthread_mutex_unlock(&lock); return ERR_BUSY; }
    }
    /* A new SaveDataMemory session must explicitly reopen its persisted blob.
     * Reset only in-memory state; never remove or truncate persisted data. */
    memory_size=0;
    memory_user=-1;
    memory_path[0]=0;
    memory_meta[0]=0;
    initialized=0;
    pthread_mutex_unlock(&lock);
    return 0;
}
static int32_t mount(int32_t user, const char *title, const DirName *dir, uint32_t mode, MountResult *result) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (user<0) return ERR_INVALID_USER;
    if (!dir || !result || !valid_name(dir->data,sizeof(dir->data)) ||
        (title && !valid_name(title,10))) return ERR_PARAMETER;
    char base[600], host[640], meta[680];
    root(user,title,base,sizeof(base));
    snprintf(host,sizeof(host),"%s/%s",base,dir->data);
    snprintf(meta,sizeof(meta),"%s/%s.sce_sys",base,dir->data);
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    struct stat st;
    int exists=!stat(host,&st) && S_ISDIR(st.st_mode);
    if ((mode & MODE_CREATE) && exists) {pthread_mutex_unlock(&lock);return ERR_EXISTS;}
    if (!(mode & (MODE_CREATE|MODE_CREATE2)) && !exists) {pthread_mutex_unlock(&lock);return ERR_NOT_FOUND;}
    int slot=-1;
    for (int i=0;i<SLOTS;++i) {
        if (slots[i].used && !strcmp(slots[i].host,host)) { pthread_mutex_unlock(&lock); return ERR_BAD_MOUNTED; }
        if (!slots[i].used && slot<0) slot=i;
    }
    if (slot<0) { pthread_mutex_unlock(&lock); return ERR_MOUNT_FULL; }
    if (!exists) {
        Param empty={0};
        if (make_dirs(meta) || write_param(meta,&empty) || make_dirs(host)) {
            pthread_mutex_unlock(&lock); return ERR_INTERNAL;
        }
    }
    char point[32];
    snprintf(point,sizeof(point),"/savedata%d",slot);
    const int read_only=(mode & MODE_RDONLY)!=0;
    if (runtime_file_mount_mode(point,host,read_only)) {
        memset(result,0,sizeof(*result));
        pthread_mutex_unlock(&lock);return ERR_INTERNAL;
    }
    slots[slot].used=1;
    slots[slot].read_only=read_only;
    snprintf(slots[slot].host,sizeof(slots[slot].host),"%s",host);
    snprintf(slots[slot].meta,sizeof(slots[slot].meta),"%s",meta);
    memset(result,0,sizeof(*result));
    memcpy(result->point.data,point,strlen(point)+1);
    result->status=exists ? 0 : 1; /* CREATED */
    ++mounts_done;
    pthread_mutex_unlock(&lock);
    printf("Runtime: save data '%s' mounted at %s (%s%s)\n",dir->data,result->point.data,
           exists ? "existing" : "created",(mode & MODE_RDONLY) ? ", read-only" : "");
    return 0;
}
static ABI int32_t save_mount(const Mount1 *m, MountResult *result) {
    if (!m) return ERR_PARAMETER;
    return mount(m->user,m->title ? m->title->data : NULL,m->dir,m->mode,result);
}
static ABI int32_t save_mount2(const Mount2 *m, MountResult *result) {
    if (!m) return ERR_PARAMETER;
    return mount(m->user,NULL,m->dir,m->mode,result);
}
static int slot_of(const MountPoint *point) {
    if (!point || strnlen(point->data,sizeof(point->data))==sizeof(point->data) || strncmp(point->data,"/savedata",9)) return -1;
    for (int slot=0;slot<SLOTS;++slot) {
        char name[16];snprintf(name,sizeof(name),"/savedata%d",slot);
        if (slots[slot].used && !strcmp(name,point->data)) return slot;
    }
    return -1;
}
static ABI int32_t save_umount(const MountPoint *point) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    int slot=slot_of(point);
    int32_t result=ERR_NOT_FOUND;
    if (slot>=0) {
        int e=runtime_file_unmount(point->data);
        if (e==EBUSY) result=ERR_BUSY;
        else if (e) result=ERR_INTERNAL;
        else { slots[slot].used=0; result=0; }
    }
    pthread_mutex_unlock(&lock);
    if (!result) runtime_quit_on_save_done();
    return result;
}
int runtime_savedata_mounted(void) {
    pthread_mutex_lock(&lock);
    int used=0;
    for (int i=0;i<SLOTS;++i) used+=slots[i].used;
    pthread_mutex_unlock(&lock);
    return used;
}
static ABI int32_t save_set_param(const MountPoint *point, uint32_t type, const void *buffer, uint64_t size) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (!buffer) return ERR_PARAMETER;
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    int slot=slot_of(point);
    if (slot<0) { pthread_mutex_unlock(&lock); return ERR_NOT_MOUNTED; }
    Param p; read_param(slots[slot].meta,&p);
    switch (type) {
    case 0: if (size<sizeof(Param)) goto bad; memcpy(&p,buffer,sizeof(p)); break;     /* ALL */
    case 1: snprintf(p.title,sizeof(p.title),"%.*s",(int)size,(const char *)buffer); break;
    case 2: snprintf(p.subtitle,sizeof(p.subtitle),"%.*s",(int)size,(const char *)buffer); break;
    case 3: snprintf(p.detail,sizeof(p.detail),"%.*s",(int)size,(const char *)buffer); break;
    case 4: if (size<4) goto bad; memcpy(&p.user_param,buffer,4); break;
    default: goto bad;
    }
    int32_t r=write_param(slots[slot].meta,&p) ? ERR_INTERNAL : 0;
    pthread_mutex_unlock(&lock);
    return r;
bad:
    pthread_mutex_unlock(&lock);
    return ERR_PARAMETER;
}
/* Icon metadata is independent of memory.dat, but each replacement must
 * preserve the old icon on failure. Validate the actual payload, not capacity. */
static int icon_valid(const Icon *icon) {
    return icon && icon->buffer && icon->data_size<=icon->buffer_size &&
           icon->data_size<=SIZE_MAX;
}
static int32_t write_icon_locked(const char *meta,const Icon *icon) {
    if(!icon_valid(icon))return ERR_PARAMETER;
    char path[768],temp[784];
    int n=snprintf(path,sizeof(path),"%s/icon0.png",meta);
    if(n<0||(size_t)n>=sizeof(path))return ERR_INTERNAL;
    n=snprintf(temp,sizeof(temp),"%s.tmp",path);
    if(n<0||(size_t)n>=sizeof(temp))return ERR_INTERNAL;
    FILE *f=fopen(temp,"wb");
    if(!f)return ERR_INTERNAL;
    size_t bytes=(size_t)icon->data_size;
    if(bytes)runtime_memory_pager_pin(icon->buffer,bytes,1);
    int failed=fwrite(icon->buffer,1,bytes,f)!=bytes;
    if(bytes)runtime_memory_pager_pin(icon->buffer,bytes,-1);
    if(!failed&&save_flush(f))failed=1;
    if(fclose(f))failed=1;
    if(!failed){
#ifdef _WIN32
        if(!MoveFileExA(temp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))failed=1;
#else
        if(rename(temp,path))failed=1;
#endif
    }
    if(failed){remove(temp);return ERR_INTERNAL;}
    return 0;
}
static ABI int32_t save_icon(const MountPoint *point, const Icon *icon) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (!icon_valid(icon)) return ERR_PARAMETER;
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    int slot=slot_of(point);
    int32_t r=slot<0 ? ERR_NOT_MOUNTED :
              slots[slot].read_only ? ERR_BAD_MOUNTED : write_icon_locked(slots[slot].meta,icon);
    pthread_mutex_unlock(&lock);
    return r;
}
static ABI int32_t save_delete(const Delete *d) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (!d || d->user<0 || !d->dir || !valid_name(d->dir->data,sizeof(d->dir->data)) ||
        (d->title && !valid_name(d->title->data,sizeof(d->title->data)))) return ERR_PARAMETER;
    char base[600], host[640], meta[680];
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    root(d->user,d->title ? d->title->data : NULL,base,sizeof(base));
    snprintf(host,sizeof(host),"%s/%s",base,d->dir->data);
    snprintf(meta,sizeof(meta),"%s/%s.sce_sys",base,d->dir->data);
    for(int i=0;i<SLOTS;++i){
        if(slots[i].used&&!strcmp(slots[i].host,host)){
            pthread_mutex_unlock(&lock);return ERR_BAD_MOUNTED;
        }
    }
    struct stat st;
    if (stat(host,&st)) {
        int32_t r=errno==ENOENT?ERR_NOT_FOUND:ERR_INTERNAL;
        pthread_mutex_unlock(&lock);return r;
    }
    remove_tree(host);
    if(!stat(host,&st)||errno!=ENOENT){pthread_mutex_unlock(&lock);return ERR_INTERNAL;}
    remove_tree(meta);
    if(!stat(meta,&st)||errno!=ENOENT){pthread_mutex_unlock(&lock);return ERR_INTERNAL;}
    pthread_mutex_unlock(&lock);
    printf("Runtime: save data '%s' deleted\n",d->dir->data);
    return 0;
}
/* SQL-LIKE pattern: % any run, _ one character. */
static int like(const char *s, const char *p) {
    if (!*p) return !*s;
    if (*p=='%') { for (;;++s) { if (like(s,p+1)) return 1; if (!*s) return 0; } }
    return *s && (*p=='_' || *p==*s) && like(s+1,p+1);
}
typedef struct { char name[32]; Param param; } Entry;
static uint32_t sort_key, sort_order;
static int compare(const void *a, const void *b) {
    const Entry *x=a, *y=b;
    int c = sort_key==1 ? (x->param.user_param>y->param.user_param)-(x->param.user_param<y->param.user_param)
          : sort_key==3 ? (x->param.mtime>y->param.mtime)-(x->param.mtime<y->param.mtime)
          : strcmp(x->name,y->name);
    return sort_order ? -c : c;
}
static ABI int32_t save_search(const SearchCond *cond, SearchResult *result) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (!cond || !result || cond->user<0 || cond->key>4 || cond->order>1 ||
        (cond->title && !valid_name(cond->title->data,sizeof(cond->title->data))) ||
        (cond->dir && strnlen(cond->dir->data,sizeof(cond->dir->data))==sizeof(cond->dir->data)) ||
        (result->names_capacity && !result->names)) return ERR_PARAMETER;
    result->hits=result->set_count=0;
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    char base[600];
    root(cond->user,cond->title ? cond->title->data : NULL,base,sizeof(base));
    Entry *entries=NULL; size_t count=0, capacity=0;
    DIR *d=opendir(base);
    for (struct dirent *e; d && (e=readdir(d));) {
        size_t n=strlen(e->d_name);
        if (e->d_name[0]=='.' || n>=32 || (n>8 && !strcmp(e->d_name+n-8,".sce_sys"))) continue;
        if (cond->dir && cond->dir->data[0] && !like(e->d_name,cond->dir->data)) continue;
        char host[640],meta[680];
        struct stat st;
        snprintf(host,sizeof(host),"%s/%s",base,e->d_name);
        if(stat(host,&st)||!S_ISDIR(st.st_mode))continue;
        snprintf(meta,sizeof(meta),"%s/%s.sce_sys",base,e->d_name);
        Param param;
        if(read_param(meta,&param))continue;
        if(count==capacity){
            size_t next=capacity?capacity*2:16;
            Entry *grown=next>SIZE_MAX/sizeof(*entries)?NULL:realloc(entries,next*sizeof(*entries));
            if(!grown){closedir(d);free(entries);pthread_mutex_unlock(&lock);return ERR_INTERNAL;}
            entries=grown;capacity=next;
        }
        memset(&entries[count],0,sizeof(entries[count]));
        snprintf(entries[count].name,32,"%s",e->d_name);
        entries[count].param=param;
        ++count;
    }
    if (d) closedir(d);
    sort_key=cond->key; sort_order=cond->order;
    if (count) qsort(entries,count,sizeof(*entries),compare);
    result->hits=(uint32_t)count;
    uint32_t set=count<result->names_capacity ? (uint32_t)count : result->names_capacity;
    for (uint32_t i=0;i<set;++i) {
        if (result->names) memcpy(result->names[i].data,entries[i].name,32);
        if (result->params) result->params[i]=entries[i].param;
        if (result->infos) { memset(&result->infos[i],0,sizeof(SearchInfo)); result->infos[i].blocks=32768; result->infos[i].free_blocks=16384; }
    }
    result->set_count=set;
    free(entries);
    pthread_mutex_unlock(&lock);
    return 0;
}
/* SaveDataMemory: one fixed-size blob per user/title. */
static ABI int32_t memory_setup(int32_t user, uint64_t size, const Param *param) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (user<0 || !size || size>INT64_MAX || (uint64_t)(off_t)size!=size) return ERR_PARAMETER;
    char base[600], dir[640];
    root(user,NULL,base,sizeof(base));
    snprintf(dir,sizeof(dir),"%s.memory",base);
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    /* A failed setup must not leave the previous title/user blob active.
     * Never truncate an existing save just because opening it for update fails. */
    memory_size=0;memory_user=-1;
    if(make_dirs(dir)){pthread_mutex_unlock(&lock);return ERR_INTERNAL;}
    snprintf(memory_meta,sizeof(memory_meta),"%s",dir);
    snprintf(memory_path,sizeof(memory_path),"%s/memory.dat",dir);
    FILE *f=fopen(memory_path,"r+b");
    int created=0;
    if (!f && errno==ENOENT) {f=fopen(memory_path,"w+b");created=f!=NULL;}
    int32_t r=ERR_INTERNAL;
    if (f) {
        if (!save_seek(f,0,SEEK_END)) {
            int64_t end=save_tell(f);
            if (end>=0 && ((uint64_t)end>=size || !ftruncate(fileno(f),(off_t)size)) && !save_flush(f)) r=0;
        }
        if (fclose(f)) r=ERR_INTERNAL;
    }
    // Saves created by older runtimes may have no parameter file. Create
    // it only if absent; never replace valid metadata on a later setup.
    if (!r) {
        char meta_path[720];snprintf(meta_path,sizeof(meta_path),"%s/param.bin",dir);
        struct stat meta_st;
        int missing=stat(meta_path,&meta_st)&&errno==ENOENT;
        if(created||missing){Param empty={0};if(write_param(dir,param?param:&empty))r=ERR_INTERNAL;}
    }
    if (!r) {memory_size=size;memory_user=user;}
    pthread_mutex_unlock(&lock);
    if (!r) printf("Runtime: save data memory ready (%llu bytes)\n",(unsigned long long)size);
    return r;
}
typedef struct { void *buf; uint64_t size; int64_t offset; uint8_t reserved[40]; } MemoryData2;
/* One transaction for all memory ranges. Keep the previous file intact on
 * invalid input, short writes, disk-full, failed flush or failed replacement.
 * Caller holds lock throughout; preserve any bytes beyond the logical size. */
static int32_t memory_write_batch_locked(int32_t user,const MemoryData2 *data,uint32_t count) {
    if(!memory_size||user!=memory_user)return ERR_MEMORY_NOT_READY;
    int changed=0;
    for(uint32_t i=0;i<count;++i){
        const MemoryData2 *d=&data[i];
        if(!d->buf||d->offset<0||(uint64_t)d->offset>memory_size||
           d->size>memory_size-(uint64_t)d->offset||d->size>SIZE_MAX)return ERR_PARAMETER;
        changed|=d->size!=0;
    }
    if(!changed)return 0;
    char temp[sizeof(memory_path)+32];
    int n=snprintf(temp,sizeof(temp),"%s.write.tmp",memory_path);
    if(n<0||(size_t)n>=sizeof(temp))return ERR_INTERNAL;
    FILE *src=fopen(memory_path,"rb");
    if(!src)return ERR_INTERNAL;
    FILE *dst=fopen(temp,"wb");
    if(!dst){fclose(src);return ERR_INTERNAL;}
    unsigned char copy[16384];
    size_t got;uint64_t copied=0;
    int failed=0;
    while((got=fread(copy,1,sizeof(copy),src))!=0){
        if(fwrite(copy,1,got,dst)!=got){failed=1;break;}
        copied+=got;
    }
    if(ferror(src)||copied<memory_size)failed=1;
    if(fclose(src))failed=1;
    for(uint32_t i=0;i<count&&!failed;++i){
        const MemoryData2 *d=&data[i];
        if(!d->size)continue;
        if(save_seek(dst,d->offset,SEEK_SET)){failed=1;break;}
        runtime_memory_pager_pin(d->buf,d->size,1);
        for(uint64_t at=0;at<d->size;at+=4096)
            (void)*(const volatile unsigned char *)((const char*)d->buf+at);
        if(fwrite(d->buf,1,(size_t)d->size,dst)!=d->size)failed=1;
        runtime_memory_pager_pin(d->buf,d->size,-1);
    }
    if(!failed&&save_flush(dst))failed=1;
    if(fclose(dst))failed=1;
    if(!failed){
#ifdef _WIN32
        if(!MoveFileExA(temp,memory_path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))failed=1;
#else
        if(rename(temp,memory_path))failed=1;
#endif
    }
    if(failed){remove(temp);return ERR_INTERNAL;}
    ++memory_writes;return 0;
}
static int32_t memory_io(int32_t user,void *buffer, uint64_t size, int64_t offset, int write) {
    if (!initialized) return ERR_NOT_INITIALIZED;
    if (!buffer || offset<0) return ERR_PARAMETER;
    /* BB_FILE_TIMING=1: the time of each call (runtime_file.c) */
    extern int runtime_file_timing(void);
    extern double runtime_file_clock_ms(void);
    extern void runtime_file_note_time(const char *op,const char *what,uint64_t size,int64_t result,double start);
    const double timing_start=runtime_file_timing() ? runtime_file_clock_ms() : 0;
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    if (!memory_size || user!=memory_user) { pthread_mutex_unlock(&lock); return ERR_MEMORY_NOT_READY; }
    if ((uint64_t)offset>memory_size || size>memory_size-(uint64_t)offset || size>SIZE_MAX) { pthread_mutex_unlock(&lock); return ERR_PARAMETER; }
    if (!size) { pthread_mutex_unlock(&lock); return 0; }
    if(write){
        MemoryData2 d={.buf=buffer,.size=size,.offset=offset};
        int32_t r=memory_write_batch_locked(user,&d,1);
        pthread_mutex_unlock(&lock);
        if(timing_start)runtime_file_note_time("savemem_set","/savedata memory",size,r,timing_start);
        return r;
    }
    FILE *f=fopen(memory_path,"rb");
    int32_t r=ERR_INTERNAL;
    if (!f) { pthread_mutex_unlock(&lock); return ERR_INTERNAL; }
    /* The C runtime hands large transfers to the system with the guest buffer: in memory,
     * and left alone by the pager, while it does (as runtime_file.c). */
    runtime_memory_pager_pin(buffer,size,1);
    /* For guest-to-disk writes the source can be read-only. Touch it
     * without writing back; for disk-to-guest reads keep destination pages writable. */
    for (uint64_t at=0; at<size; at+=4096) {
        volatile unsigned char *b=(volatile unsigned char *)buffer+at;
        if (write) { (void)*b; } else { *b=*b; }
    }
    if (!save_seek(f,offset,SEEK_SET) &&
        (write ? fwrite(buffer,1,(size_t)size,f) : fread(buffer,1,(size_t)size,f))==size &&
        (!write || !save_flush(f))) r=0;
    runtime_memory_pager_pin(buffer,size,-1);
    if (fclose(f)) r=ERR_INTERNAL;
    if (!r && write) ++memory_writes;
    pthread_mutex_unlock(&lock);
    if (timing_start) runtime_file_note_time(write ? "savemem_set" : "savemem_get","/savedata memory",size,r,timing_start);
    return r;
}
static ABI int32_t memory_get(int32_t user, void *buffer, uint64_t size, int64_t offset) { return memory_io(user,buffer,size,offset,0); }
static ABI int32_t memory_set(int32_t user, void *buffer, uint64_t size, int64_t offset) { return memory_io(user,buffer,size,offset,1); }
/* God of War (2026-11-03): SaveDataMemory2 (SDK 4.5+) on the same blob, one slot. Layouts as the
 * SDK's: setup {option, user, size, icon size, param*, icon*, slot}, result {existed size},
 * get {user, data*, param*, icon*, slot}, set {user, data*, param*, icon*, count, slot},
 * data {buffer, size, offset}. */

typedef struct { uint32_t option; int32_t user; uint64_t size, icon_size; const Param *param; const void *icon; uint32_t slot; uint8_t reserved[20]; } MemorySetup2;
typedef struct { uint64_t existed; uint8_t reserved[16]; } MemorySetupResult2;
typedef struct { int32_t user; uint8_t pad[4]; MemoryData2 *data; Param *param; void *icon; uint32_t slot; uint8_t reserved[28]; } MemoryGet2;
typedef struct { int32_t user; uint8_t pad[4]; const MemoryData2 *data; const Param *param; const void *icon; uint32_t count, slot; uint8_t reserved[24]; } MemorySet2;
static ABI int32_t memory_setup2(const MemorySetup2 *s, MemorySetupResult2 *result) {
    if (!s) return ERR_PARAMETER;
    char base[600], path[700];
    root(s->user,NULL,base,sizeof(base));
    snprintf(path,sizeof(path),"%s.memory/memory.dat",base);
    struct stat st;
    const uint64_t existed=!stat(path,&st) ? (uint64_t)st.st_size : 0;
    const int32_t r=memory_setup(s->user,s->size,s->param);
    if (!r && result) { memset(result,0,sizeof(*result)); result->existed=existed; }
    printf("Runtime: save data memory 2 setup (%llu bytes, %llu existed, slot %u): %d\n",
           (unsigned long long)s->size,(unsigned long long)existed,s->slot,r);
    return r;
}
static ABI int32_t memory_get2(const MemoryGet2 *g) {
    if (!g) return ERR_PARAMETER;
    if (!initialized) return ERR_NOT_INITIALIZED;
    if(g->data){int32_t r=memory_io(g->user,g->data->buf,g->data->size,g->data->offset,0);if(r)return r;}
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    int32_t r=(!memory_size||g->user!=memory_user)?ERR_MEMORY_NOT_READY:0;
    if(!r&&g->param&&read_param(memory_meta,g->param))r=ERR_INTERNAL;
    if(!r&&g->icon){
        Icon *icon=g->icon;icon->data_size=0;
        char path[720];snprintf(path,sizeof(path),"%s/icon0.png",memory_meta);
        FILE *f=fopen(path,"rb");
        if(f){if(icon->buffer&&icon->buffer_size<=SIZE_MAX)
            icon->data_size=fread((void*)icon->buffer,1,(size_t)icon->buffer_size,f);
            fclose(f);}
    }
    pthread_mutex_unlock(&lock);
    return r;
}
static ABI int32_t memory_set2(const MemorySet2 *s) {
    if (!s || s->count>1024 || (s->icon&&!icon_valid(s->icon))) return ERR_PARAMETER;
    if (!initialized) return ERR_NOT_INITIALIZED;
    pthread_mutex_lock(&lock);
    if (!initialized) { pthread_mutex_unlock(&lock); return ERR_NOT_INITIALIZED; }
    int32_t r=(!memory_size||s->user!=memory_user)?ERR_MEMORY_NOT_READY:0;
    if(!r&&s->data)r=memory_write_batch_locked(s->user,s->data,s->count?s->count:1);
    if(!r&&s->param&&write_param(memory_meta,s->param))r=ERR_INTERNAL;
    if(!r&&s->icon)r=write_icon_locked(memory_meta,s->icon);
    pthread_mutex_unlock(&lock);
    return r;
}
static ABI int32_t memory_sync(const void *sync) { (void)sync; return 0; } /* successful writes have already been flushed */
static ABI int32_t event_result(const void *param, void *event) { (void)param; (void)event; return ERR_NOT_FOUND; }

/* Spider-Man port (2026-11-04): no backups are kept: nothing to check or restore. */
static ABI int32_t save_no_backup(const void *param) { (void)param; return ERR_NOT_FOUND; }
static ABI int32_t save_clear_progress(void) { return 0; }
static const RuntimeExport exports[]={
    {"sceSaveDataInitialize",save_initialize}, {"sceSaveDataInitialize2",save_initialize},
    {"sceSaveDataInitialize3",save_initialize}, {"sceSaveDataTerminate",save_terminate},
    {"sceSaveDataMount",save_mount}, {"sceSaveDataMount2",save_mount2}, {"sceSaveDataUmount",save_umount}, {"sceSaveDataUmountWithBackup",save_umount},
    {"sceSaveDataCheckBackupData",save_no_backup}, {"sceSaveDataRestoreBackupData",save_no_backup},
    {"sceSaveDataClearProgress",save_clear_progress},
    {"sceSaveDataSetParam",save_set_param}, {"sceSaveDataSaveIcon",save_icon}, {"sceSaveDataDelete",save_delete},
    {"sceSaveDataDirNameSearch",save_search},
    {"sceSaveDataSetupSaveDataMemory",memory_setup}, {"sceSaveDataGetSaveDataMemory",memory_get},
    {"sceSaveDataSetSaveDataMemory",memory_set},
    {"sceSaveDataSetupSaveDataMemory2",memory_setup2}, {"sceSaveDataGetSaveDataMemory2",memory_get2},
    {"sceSaveDataSetSaveDataMemory2",memory_set2}, {"sceSaveDataSyncSaveDataMemory",memory_sync},
    {"sceSaveDataGetEventResult",event_result},
};
uintptr_t runtime_savedata_resolve(const char *name) { return RUNTIME_LOOKUP(exports,name); }
void runtime_savedata_report(void) { printf("Runtime: save data mounts=%zu, memory writes=%zu\n",mounts_done,memory_writes); }

