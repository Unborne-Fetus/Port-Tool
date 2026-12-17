/* Local libnx host ABI. No instruction decoding or dynamic CPU fallback. */
#define _DEFAULT_SOURCE
#include "cpu.h"
#include "host.h"
#include <errno.h>
#include <sys/stat.h>
#include <time.h>
#include <ctype.h>
#ifndef A64_BUILD_ID
#error Build this local port with Port Tool build-switch to bind save states to its sources.
#endif
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <direct.h>
#define make_directory(p) _mkdir(p)
#else
#include <unistd.h>
#define make_directory(p) mkdir(p,0700)
#endif

static A64 machine;
static const char *data_root="porttool-data";
static FILE *guest_files[32];
static uint64_t max_ticks,save_at=UINT64_MAX,load_at=UINT64_MAX;
static uint64_t fixed_epoch=UINT64_MAX;
static unsigned save_request,saves_written,saves_loaded,fast_mode;
static FILE *trace_file;
typedef struct {uint64_t tick,buttons;} InputEvent;
static InputEvent input_events[8192];
static unsigned input_count,input_next;
static uint64_t scripted_buttons;
static void a64_import(A64*,const char*);
#include "program.inc"
#include "assets.inc"
static const A64RomFile *rom_files[32];
static size_t rom_positions[32];

static const A64RomFile *rom_handle(uint64_t n){return n>=1&&n<32?rom_files[n]:NULL;}
static const A64RomFile *rom_find(A64*c,const char*name){
    if(!c->romfs_mounted||strncmp(name,"romfs:/",7))return NULL;
    for(unsigned i=0;i<A64_ROMFS_FILES;i++)if(!strcmp(name+7,a64_romfs_files[i].name))return &a64_romfs_files[i];
    return NULL;
}
static int rom_stat(A64*c,const char*name,uint64_t output){
    if(!c->romfs_mounted||strncmp(name,"romfs:/",7))return 0;
    const A64RomFile*f=rom_find(c,name);unsigned directory=!name[7];size_t n=strlen(name+7);
    for(unsigned i=0;!directory&&!f&&i<A64_ROMFS_FILES;i++)
        if(!strncmp(name+7,a64_romfs_files[i].name,n)&&a64_romfs_files[i].name[n]=='/')directory=1;
    if(!f&&!directory)return 0;
    memset(a64_writable(c,output,104),0,104);a64_store(c,output+4,4,directory?0040555:0100444);
    a64_store(c,output+8,2,1);a64_store(c,output+16,8,f?f->size:0);a64_store(c,output+72,8,4096);
    a64_store(c,output+80,8,f?(f->size+511)/512:0);return 1;
}

static uint32_t fingerprint(const void *data,size_t bytes){const unsigned char*p=data;uint32_t h=2166136261u;for(size_t i=0;i<bytes;i++)h=(h^p[i])*16777619u;return h;}
static uint64_t allocate(A64*c,uint64_t bytes){
    if(!bytes)bytes=1;if(bytes>A64_MEMORY/2){a64_fail(c,"guest allocation too large");return 0;}bytes=(bytes+15)&~15ull;
    for(unsigned i=0;i<c->allocations;i++)if(!c->blocks[i].used&&c->blocks[i].size>=bytes){c->blocks[i].used=1;return c->blocks[i].address;}
    if(c->allocations>=A64_BLOCKS||c->heap+bytes>c->base+A64_MEMORY-1024*1024){a64_fail(c,"guest heap exhausted");return 0;}
    A64Allocation*b=&c->blocks[c->allocations++];b->address=c->heap;b->size=bytes;b->used=1;c->heap+=bytes;return b->address;
}
static void release(A64*c,uint64_t p){if(!p)return;for(unsigned i=0;i<c->allocations;i++)if(c->blocks[i].address==p&&c->blocks[i].used){c->blocks[i].used=0;return;}a64_fail(c,"invalid guest free");}
static char *guest_string(A64*c,uint64_t p){
    unsigned char*text=a64_pointer(c,p,1);size_t max=A64_MEMORY-(size_t)(p-c->base);if(max>1024*1024)max=1024*1024;
    if(!memchr(text,0,max)){a64_fail(c,"unterminated guest string");return "";}return (char*)text;
}
static int local_path(const char *guest,char *path,size_t capacity){
    if(!strncmp(guest,"sdmc:/",6))guest+=6;
    if(!*guest||*guest=='/'||strlen(data_root)+strlen(guest)+2>=capacity)return 0;
    snprintf(path,capacity,"%s/",data_root);size_t used=strlen(path);
    const char*part=guest;
    for(const char*p=guest;;p++){
        if(*p=='\\'||*p==':'||(unsigned char)*p<32&&*p)return 0;
        if(*p=='/'||!*p){size_t n=(size_t)(p-part);if(!n||n>120||(n==1&&part[0]=='.')||(n==2&&part[0]=='.'&&part[1]=='.')||part[n-1]=='.'||part[n-1]==' ')return 0;
            char device[16];size_t d=0;while(d<n&&part[d]!='.'&&d<15){device[d]=(char)toupper((unsigned char)part[d]);d++;}device[d]=0;
            if(!strcmp(device,"CON")||!strcmp(device,"PRN")||!strcmp(device,"AUX")||!strcmp(device,"NUL")||!strcmp(device,"CONIN$")||!strcmp(device,"CONOUT$")||d==4&&(!strncmp(device,"COM",3)||!strncmp(device,"LPT",3))&&device[3]>='1'&&device[3]<='9')return 0;
            memcpy(path+used,part,n);used+=n;path[used]=0;
#if defined(_WIN32)
            DWORD attr=GetFileAttributesA(path);if(attr!=INVALID_FILE_ATTRIBUTES&&(attr&FILE_ATTRIBUTE_REPARSE_POINT))return 0;
#else
            struct stat st;if(!lstat(path,&st)&&S_ISLNK(st.st_mode))return 0;
#endif
            if(!*p)break;path[used++]='/';part=p+1;
        }
    }
    return 1;
}
static FILE*file_handle(uint64_t n){return n>=1&&n<32?guest_files[n]:NULL;}

/* Integer/string formatting only; unsupported format types fail explicitly. */
static uint64_t format_string(A64*c,uint64_t destination,size_t capacity,uint64_t format,unsigned arg){
    char *f=guest_string(c,format);char text[8192];size_t used=0;
    for(size_t i=0;f[i]&&used+1<sizeof text;i++){
        if(f[i]!='%'){text[used++]=f[i];continue;}i++;if(f[i]=='%'){text[used++]='%';continue;}
        char spec[32]="%";unsigned at=1;while(f[i]&&strchr("-+ #0.123456789",f[i])&&at<20)spec[at++]=f[i++];
        unsigned length=0;while(f[i]=='l'||f[i]=='z'){length++;i++;}char kind=f[i];
        uint64_t v=arg<8?c->x[arg]:a64_load(c,c->sp+(arg-8)*8,8);arg++;
        char out[4096];int count=0;
        if(strchr("diuoxX",kind)&&kind){spec[at++]='l';spec[at++]='l';spec[at++]=kind;spec[at]=0;
            if(kind=='d'||kind=='i')count=snprintf(out,sizeof out,spec,(long long)(length?(int64_t)v:(int32_t)v));
            else count=snprintf(out,sizeof out,spec,(unsigned long long)(length?v:(uint32_t)v));
        }else if(kind=='s'){spec[at++]='s';spec[at]=0;count=snprintf(out,sizeof out,spec,guest_string(c,v));}
        else if(kind=='c'){spec[at++]='c';spec[at]=0;count=snprintf(out,sizeof out,spec,(int)v);}
        else {a64_fail(c,"unsupported guest printf format");return 0;}
        if(count<0||(size_t)count>=sizeof out||used+(size_t)count>=sizeof text){a64_fail(c,"guest formatted string too large");return 0;}
        memcpy(text+used,out,(size_t)count);used+=(size_t)count;
    }
    text[used]=0;
    if(destination&&capacity){size_t n=used<capacity-1?used:capacity-1;memcpy(a64_writable(c,destination,n+1),text,n);a64_store(c,destination+n,1,0);}
    return used;
}

static void a64_import(A64*c,const char*name){
    uint64_t *x=c->x,result=0;
#define API(s) (!strcmp(name,s))
    if(API("appletMainLoop")){c->ticks++;result=!host_closed&&(!max_ticks||c->ticks<=max_ticks);c->yielded=1;}
    else if(API("nwindowGetDefault"))result=c->base+0x100;
    else if(API("framebufferCreate")){
        if(!x[2]||!x[3]||x[2]>1920||x[3]>1080||(x[4]!=1&&x[4]!=2)){a64_fail(c,"unsupported framebuffer size or pixel format");return;}
        c->width=(uint32_t)x[2];c->height=(uint32_t)x[3];c->format=(uint32_t)x[4];c->framebuffer=allocate(c,x[2]*x[3]*4);
        /* The first member survives by-value Framebuffer copies. */
        a64_store(c,x[0],8,UINT64_C(0x50544642));
    }
    else if(API("framebufferMakeLinear"))c->linear=1;
    else if(API("framebufferBegin")){if(!c->linear||a64_load(c,x[0],8)!=UINT64_C(0x50544642)){a64_fail(c,"expected a created linear framebuffer");return;}if(x[1])a64_store(c,x[1],4,c->width*4);result=c->framebuffer;}
    else if(API("framebufferEnd")){if(!c->framebuffer){a64_fail(c,"framebufferEnd without framebuffer");return;}c->dirty=1;c->frames++;}
    else if(API("framebufferClose")){/* Keep last pixels available for presentation/evidence. */}
    else if(API("padConfigureInput")){if(x[0]!=1){a64_fail(c,"only one local gamepad is supported");return;}}
    else if(API("padInitializeWithMask")){memset(a64_writable(c,x[0],56),0,56);a64_store(c,x[0],1,1);a64_store(c,x[0]+1,1,1);a64_store(c,x[0]+4,4,1);a64_store(c,x[0]+8,4,1);}
    else if(API("padUpdate")){uint64_t old=a64_load(c,x[0]+16,8);a64_store(c,x[0]+24,8,old);a64_store(c,x[0]+16,8,c->buttons);}
    else if(API("svcSleepThread")){if((int64_t)x[0]>0){a64_fail(c,"timed sleeps are unsupported");return;}c->yielded=1;}
    else if(API("malloc")||API("_Znwm")||API("_Znam"))result=allocate(c,x[0]);
    else if(API("calloc")){if(x[1]&&x[0]>A64_MEMORY/x[1]){a64_fail(c,"calloc overflow");return;}uint64_t n=x[0]*x[1];result=allocate(c,n);if(result)memset(a64_pointer(c,result,n),0,(size_t)n);}
    else if(API("realloc")){if(!x[0])result=allocate(c,x[1]);else if(!x[1])release(c,x[0]);else {unsigned i;for(i=0;i<c->allocations;i++)if(c->blocks[i].used&&c->blocks[i].address==x[0])break;if(i==c->allocations){a64_fail(c,"invalid realloc");return;}if(c->blocks[i].size>=x[1])result=x[0];else{result=allocate(c,x[1]);if(result)memcpy(a64_pointer(c,result,x[1]),a64_pointer(c,x[0],c->blocks[i].size),(size_t)c->blocks[i].size);release(c,x[0]);}}}
    else if(API("free")||API("_ZdlPv")||API("_ZdaPv")||API("_ZdlPvm")||API("_ZdaPvm"))release(c,x[0]);
    else if(API("memcpy")||API("memmove")){memmove(a64_writable(c,x[0],x[2]),a64_pointer(c,x[1],x[2]),(size_t)x[2]);result=x[0];}
    else if(API("memset")){memset(a64_writable(c,x[0],x[2]),(int)x[1],(size_t)x[2]);result=x[0];}
    else if(API("memcmp"))result=(uint64_t)(int64_t)memcmp(a64_pointer(c,x[0],x[2]),a64_pointer(c,x[1],x[2]),(size_t)x[2]);
    else if(API("strlen"))result=strlen(guest_string(c,x[0]));
    else if(API("strcmp"))result=(uint64_t)(int64_t)strcmp(guest_string(c,x[0]),guest_string(c,x[1]));
    else if(API("strncmp"))result=(uint64_t)(int64_t)strncmp(guest_string(c,x[0]),guest_string(c,x[1]),(size_t)x[2]);
    else if(API("strcpy")||API("strcat")){char*s=guest_string(c,x[1]);size_t n=strlen(s)+1;uint64_t dest=x[0]+(API("strcat")?strlen(guest_string(c,x[0])):0);memmove(a64_writable(c,dest,n),s,n);result=x[0];}
    else if(API("strncpy")){strncpy((char*)a64_writable(c,x[0],x[2]),guest_string(c,x[1]),(size_t)x[2]);result=x[0];}
    else if(API("strchr")||API("strrchr")){char*s=guest_string(c,x[0]);char*p=API("strchr")?strchr(s,(int)x[1]):strrchr(s,(int)x[1]);result=p?x[0]+(uint64_t)(p-s):0;}
    /* Same 64-bit LCG as newlib rand(), independent of host libc. */
    else if(API("srand"))c->rng=(uint32_t)x[0];
    else if(API("rand")){c->rng=c->rng*UINT64_C(6364136223846793005)+1;result=(c->rng>>32)&0x7fffffff;}
    else if(API("snprintf"))result=format_string(c,x[0],(size_t)x[1],x[2],3);
    else if(API("sprintf"))result=format_string(c,x[0],8192,x[1],2);
    else if(API("printf")||API("puts")){a64_fail(c,"console text output is not supported by the framebuffer runtime");return;}
    else if(API("abort")){a64_fail(c,"guest abort");return;}
    else if(API("exit")){c->pc=A64_RETURN;return;}
    else if(API("__assert_func")||API("__stack_chk_fail")||API("__cxa_pure_virtual")||API("__cxa_throw")||!strncmp(name,"_ZSt",5)) {a64_fail(c,"guest C++ exception/assertion is unsupported");return;}
    else if(API("__cxa_atexit")||API("atexit")){if(c->exit_count>=64){a64_fail(c,"too many guest exit callbacks");return;}c->exit_actions[c->exit_count++]=(A64ExitAction){x[0],API("atexit")?0:x[1]};}
    else if(API("__cxa_guard_acquire")){result=!a64_load(c,x[0],1);if(result){if(a64_load(c,x[0]+1,1)){a64_fail(c,"recursive C++ static initialization");return;}a64_store(c,x[0]+1,1,1);}}
    else if(API("__cxa_guard_release")){a64_store(c,x[0],1,1);a64_store(c,x[0]+1,1,0);}
    else if(API("__cxa_guard_abort"))a64_store(c,x[0]+1,1,0);
    else if(API("time")){result=c->wall_epoch+c->ticks/60;if(x[0])a64_store(c,x[0],8,result);}
    else if(API("stat")){char path[1024];char*name=guest_string(c,x[0]);result=UINT64_MAX;
        if(!strncmp(name,"romfs:/",7)){if(rom_stat(c,name,x[1]))result=0;}
        else if(local_path(name,path,sizeof path)){
#if defined(_WIN32)
        struct _stat64 s;int ok=_stat64(path,&s)==0;
#else
        struct stat s;int ok=stat(path,&s)==0;
#endif
        if(ok){/* newlib AArch64 stat ABI, checked against the pinned SDK. */
            memset(a64_writable(c,x[1],104),0,104);a64_store(c,x[1],2,(uint64_t)s.st_dev);a64_store(c,x[1]+2,2,(uint64_t)s.st_ino);
            a64_store(c,x[1]+4,4,(uint64_t)s.st_mode);a64_store(c,x[1]+8,2,(uint64_t)s.st_nlink);a64_store(c,x[1]+16,8,(uint64_t)s.st_size);
            a64_store(c,x[1]+24,8,(uint64_t)s.st_atime);a64_store(c,x[1]+40,8,(uint64_t)s.st_mtime);a64_store(c,x[1]+56,8,(uint64_t)s.st_ctime);
            a64_store(c,x[1]+72,8,4096);a64_store(c,x[1]+80,8,((uint64_t)s.st_size+511)/512);result=0;}
    }}
    else if(API("romfsInit")){c->romfs_mounted=A64_ROMFS_PRESENT;result=A64_ROMFS_PRESENT?0:UINT64_MAX;}
    else if(API("romfsExit")){c->romfs_mounted=0;for(unsigned i=1;i<32;i++){rom_files[i]=NULL;rom_positions[i]=0;}}
    else if(API("audoutInitialize")){c->audio_initialized=1;}
    else if(API("audoutExit")){c->audio_initialized=0;c->audio_started=0;}
    else if(API("audoutStartAudioOut")){if(!c->audio_initialized){a64_fail(c,"audio not initialized");return;}c->audio_started=1;}
    else if(API("audoutStopAudioOut"))c->audio_started=0;
    else if(API("audoutGetSampleRate"))result=48000;
    else if(API("audoutGetChannelCount"))result=2;
    else if(API("audoutAppendAudioOutBuffer")){uint64_t data=a64_load(c,x[0]+8,8),capacity=a64_load(c,x[0]+16,8),size=a64_load(c,x[0]+24,8),off=a64_load(c,x[0]+32,8);if(!c->audio_initialized||!c->audio_started||size>capacity||off>capacity-size||size>1024*1024||size%4||c->audio_count==8){a64_fail(c,"invalid/unsupported PCM audio buffer or full queue");return;}for(unsigned i=0;i<c->audio_count;i++)if(c->audio_queue[(c->audio_head+i)%8]==x[0]){a64_fail(c,"audio buffer submitted twice before release");return;}host_audio(a64_pointer(c,data+off,size),(size_t)size,48000,2);c->audio_buffers++;c->audio_queue[(c->audio_head+c->audio_count++)%8]=x[0];}
    else if(API("audoutGetReleasedAudioOutBuffer")||API("audoutWaitPlayFinish")){
        if(API("audoutWaitPlayFinish")&&c->audio_count&&!host_audio_completed()&&x[2]){
            if(x[2]!=UINT64_MAX){a64_fail(c,"finite audio wait timeouts are unsupported");return;}
            host_audio_wait();if(!host_audio_completed()&&!host_closed){c->yielded=1;return;}
        }
        unsigned ready=c->audio_count&&host_audio_completed();a64_store(c,x[0],8,ready?c->audio_queue[c->audio_head]:0);a64_store(c,x[1],4,ready?1:0);
        if(ready){c->audio_head=(c->audio_head+1)%8;c->audio_count--;}
    }
    else if(API("fopen")){char path[1024];char*mode=guest_string(c,x[1]),*name=guest_string(c,x[0]);result=0;
        if(!strncmp(name,"romfs:/",7)){const A64RomFile*f=rom_find(c,name);if(f&&(!strcmp(mode,"r")||!strcmp(mode,"rb")))for(unsigned i=1;i<32;i++)if(!guest_files[i]&&!rom_files[i]){rom_files[i]=f;rom_positions[i]=0;result=i;break;}}
        else if(local_path(name,path,sizeof path)&&(*mode=='r'||*mode=='w'||*mode=='a')&&strspn(mode,"rwa+b")==strlen(mode)){
            for(unsigned i=1;i<32;i++)if(!guest_files[i]&&!rom_files[i]){guest_files[i]=fopen(path,mode);result=guest_files[i]?i:0;break;}}
    }
    else if(API("fclose")){FILE*f=file_handle(x[0]);result=rom_handle(x[0])?0:f?(uint64_t)(int64_t)fclose(f):UINT64_MAX;if(x[0]>=1&&x[0]<32){guest_files[x[0]]=NULL;rom_files[x[0]]=NULL;rom_positions[x[0]]=0;}}
    else if(API("fread")||API("fwrite")){FILE*f=file_handle(x[3]);const A64RomFile*r=rom_handle(x[3]);if(x[2]&&x[1]>A64_MEMORY/x[2]){a64_fail(c,"file IO size overflow");return;}size_t bytes=(size_t)(x[1]*x[2]);void*p=API("fread")?a64_writable(c,x[0],bytes):a64_pointer(c,x[0],bytes);
        if(r){result=0;if(API("fread")&&x[1]){size_t available=r->size-rom_positions[x[3]];if(bytes>available)bytes=available;memcpy(p,a64_romfs_blob+r->offset+rom_positions[x[3]],bytes);rom_positions[x[3]]+=bytes;result=bytes/x[1];}}
        else result=!f?0:(API("fread")?fread(p,(size_t)x[1],(size_t)x[2],f):fwrite(p,(size_t)x[1],(size_t)x[2],f));}
    else if(API("fseek")){FILE*f=file_handle(x[0]);const A64RomFile*r=rom_handle(x[0]);result=UINT64_MAX;
        if(r&&x[2]<=2){size_t base=x[2]==0?0:x[2]==1?rom_positions[x[0]]:r->size;int64_t delta=(int64_t)x[1];
            if(delta>=-(int64_t)base&&delta<=(int64_t)(r->size-base)){rom_positions[x[0]]=base+delta;result=0;}}
        else if(f)result=(uint64_t)(int64_t)fseek(f,(long)(int64_t)x[1],(int)x[2]);}
    else if(API("ftell")){FILE*f=file_handle(x[0]);result=rom_handle(x[0])?rom_positions[x[0]]:f?(uint64_t)(int64_t)ftell(f):UINT64_MAX;}
    else if(API("fflush")){FILE*f=file_handle(x[0]);result=rom_handle(x[0])?0:f?(uint64_t)(int64_t)fflush(f):UINT64_MAX;}
    else if(API("mkdir")||API("remove")){char path[1024];result=local_path(guest_string(c,x[0]),path,sizeof path)?(uint64_t)(int64_t)(API("mkdir")?make_directory(path):remove(path)):UINT64_MAX;}
    else if(API("rename")){char a[1024],b[1024];result=local_path(guest_string(c,x[0]),a,sizeof a)&&local_path(guest_string(c,x[1]),b,sizeof b)?(uint64_t)(int64_t)rename(a,b):UINT64_MAX;}
    else {a64_fail(c,"unimplemented host ABI import");return;}
    x[0]=result;c->pc=x[30];
#undef API
}

typedef struct {char magic[8],build_id[65];uint32_t version,context_size,image,low_size,stack_size,checksum;} SaveHeader;
static int snapshot(int load){
    A64*c=&machine;for(unsigned i=1;i<32;i++)if(guest_files[i]||rom_files[i]){fprintf(stderr,"Save state requires closed guest files\n");return 0;}
    if(!load&&(c->exited||c->failed))return 0;
    if(c->audio_started||c->audio_count){fprintf(stderr,"Save state during active audio is unsupported\n");return 0;}
    char path[1024],temp[1024];if(!local_path("state.bin",path,sizeof path)||!local_path("state.tmp",temp,sizeof temp))return 0;
    const unsigned stack=1024*1024;SaveHeader h;memset(&h,0,sizeof h);memcpy(h.magic,"PTA64SV",7);snprintf(h.build_id,sizeof h.build_id,"%s",A64_BUILD_ID);h.version=2;h.context_size=sizeof(A64);h.image=fingerprint(a64_image,sizeof a64_image);h.low_size=(uint32_t)(c->heap-c->base);h.stack_size=stack;
    if(load){FILE*f=fopen(path,"rb");if(!f)return 0;SaveHeader got;A64 saved;int ok=fread(&got,1,sizeof got,f)==sizeof got&&memcmp(got.magic,h.magic,8)==0&&memcmp(got.build_id,h.build_id,sizeof h.build_id)==0&&got.version==2&&got.context_size==sizeof saved&&got.image==h.image&&got.low_size>=A64_IMAGE_END&&got.low_size<A64_MEMORY-stack&&got.stack_size==stack;
        unsigned char*memory=ok?calloc(1,A64_MEMORY):NULL;ok=ok&&memory&&fread(&saved,1,sizeof saved,f)==sizeof saved;
        ok=ok&&saved.mem==NULL&&saved.base==A64_BASE&&saved.text_end==A64_BASE+A64_TEXT_SIZE&&saved.heap==A64_BASE+got.low_size&&saved.allocations<=A64_BLOCKS&&saved.exit_count<=64&&saved.running_main==1&&!saved.failed&&!saved.exited&&memchr(saved.error,0,sizeof saved.error)&&saved.sp>=A64_BASE+A64_MEMORY-stack&&saved.sp<=A64_BASE+A64_MEMORY&&saved.width<=1920&&saved.height<=1080&&!saved.audio_started&&!saved.audio_count&&saved.audio_head<8&&saved.romfs_mounted<=A64_ROMFS_PRESENT;
        if(ok)ok=fread(memory,1,got.low_size,f)==got.low_size&&fread(memory+A64_MEMORY-stack,1,stack,f)==stack&&fgetc(f)==EOF;
        if(ok){uint32_t hash=fingerprint(&saved,sizeof saved)^fingerprint(memory,got.low_size)^fingerprint(memory+A64_MEMORY-stack,stack);ok=hash==got.checksum;
            for(unsigned i=0;i<saved.allocations&&ok;i++)ok=saved.blocks[i].address>=A64_BASE&&saved.blocks[i].address<saved.heap&&saved.blocks[i].size<=saved.heap-saved.blocks[i].address;
            if(saved.framebuffer)ok=ok&&saved.framebuffer>=A64_BASE&&saved.framebuffer<=saved.heap&&(uint64_t)saved.width*saved.height*4<=saved.heap-saved.framebuffer;
        }
        fclose(f);if(ok){free(c->mem);*c=saved;c->mem=memory;c->dirty=1;c->yielded=1;saves_loaded++;}else free(memory);return ok;
    }
    A64 saved=*c;saved.mem=NULL;h.checksum=fingerprint(&saved,sizeof saved)^fingerprint(c->mem,h.low_size)^fingerprint(c->mem+A64_MEMORY-stack,stack);
    FILE*f=fopen(temp,"wb");if(!f)return 0;int ok=fwrite(&h,1,sizeof h,f)==sizeof h&&fwrite(&saved,1,sizeof saved,f)==sizeof saved&&fwrite(c->mem,1,h.low_size,f)==h.low_size&&fwrite(c->mem+A64_MEMORY-stack,1,stack,f)==stack;
    if(fclose(f))ok=0;
#if defined(_WIN32)
    if(ok)ok=MoveFileExA(temp,path,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=0;
#else
    if(ok)ok=rename(temp,path)==0;
#endif
    if(!ok)remove(temp);else saves_written++;return ok;
}
static void host_save_request(int request){save_request=(unsigned)request;}
static void execute_until_boundary(void){
    A64*c=&machine;c->yielded=0;c->loop_budget=64000000;unsigned budget=0;
    while(!c->yielded&&!c->exited){if(c->pc==A64_RETURN){if(c->running_main&&c->exit_count){A64ExitAction action=c->exit_actions[--c->exit_count];c->pc=action.function;c->x[0]=action.argument;c->x[30]=A64_RETURN;}else {c->exited=1;break;}}a64_dispatch(c);if(++budget>10000000){a64_fail(c,"compiled-call budget exceeded before applet boundary");break;}}
}
static void trace_frame(void){
    A64*c=&machine;if(!trace_file)return;
    uint32_t hash=0,score_hash=0;unsigned green=0,red=0;int gx0=INT_MAX,gy0=INT_MAX,gx1=-1,gy1=-1,rx0=INT_MAX,ry0=INT_MAX,rx1=-1,ry1=-1;
    if(c->framebuffer){unsigned char*p=a64_pointer(c,c->framebuffer,(uint64_t)c->width*c->height*4);hash=fingerprint(p,(size_t)c->width*c->height*4);score_hash=fingerprint(p,(size_t)c->width*(c->height<80?c->height:80)*4);
        for(unsigned y=0;y<c->height;y++)for(unsigned x=0;x<c->width;x++){size_t i=((size_t)y*c->width+x)*4;
            if(p[i]==0&&p[i+1]==255&&p[i+2]==0){green++;if((int)x<gx0)gx0=x;if((int)y<gy0)gy0=y;if((int)x>gx1)gx1=x;if((int)y>gy1)gy1=y;}
            if(p[i]==255&&p[i+1]==0&&p[i+2]==0){red++;if((int)x<rx0)rx0=x;if((int)y<ry0)ry0=y;if((int)x>rx1)rx1=x;if((int)y>ry1)ry1=y;}
        }
    }
    fprintf(trace_file,"{\"tick\":%llu,\"frames\":%llu,\"buttons\":%llu,\"hash\":%u,\"top_hash\":%u,\"green\":%u,\"red\":%u,\"green_bounds\":[%d,%d,%d,%d],\"red_bounds\":[%d,%d,%d,%d]}\n",(unsigned long long)c->ticks,(unsigned long long)c->frames,(unsigned long long)c->buttons,hash,score_hash,green,red,gx0,gy0,gx1,gy1,rx0,ry0,rx1,ry1);
    fflush(trace_file);
}
static int game_start(void){
    A64*c=&machine;memset(c,0,sizeof *c);c->base=A64_BASE;c->mem=calloc(1,A64_MEMORY);if(!c->mem)return 0;
    memcpy(c->mem,a64_image,sizeof a64_image);c->text_end=c->base+A64_TEXT_SIZE;c->sp=c->base+A64_MEMORY-16;c->heap=c->base+((A64_IMAGE_END+4095)&~4095u);c->rng=1;
    c->wall_epoch=fixed_epoch==UINT64_MAX?(uint64_t)time(NULL):fixed_epoch;fesetround(FE_TONEAREST);
    make_directory(data_root);
    for(unsigned i=0;a64_constructors[i]&&!c->failed;i++){c->pc=c->base+a64_constructors[i];c->x[30]=A64_RETURN;execute_until_boundary();if(c->yielded&&!c->exited){a64_fail(c,"constructor unexpectedly yielded");break;}c->exited=0;}
    c->pc=c->base+A64_MAIN;c->x[0]=0;c->x[1]=0;c->x[30]=A64_RETURN;
    c->running_main=1;for(unsigned i=0;a64_finalizers[i];i++){if(c->exit_count>=64){a64_fail(c,"too many static finalizers");break;}c->exit_actions[c->exit_count++]=(A64ExitAction){c->base+a64_finalizers[i],0};}
    return !c->failed;
}
static int game_tick(void){
    A64*c=&machine;if(c->exited)return 0;
    while(input_next<input_count&&input_events[input_next].tick<=c->ticks)scripted_buttons=input_events[input_next++].buttons;
    c->buttons=host_poll()|scripted_buttons;
    execute_until_boundary();
    if(c->dirty&&c->framebuffer){host_present(a64_pointer(c,c->framebuffer,(uint64_t)c->width*c->height*4),c->width,c->height);c->dirty=0;}
    if(c->ticks==save_at||save_request==1){if(!snapshot(0))fprintf(stderr,"Save state failed\n");save_at=UINT64_MAX;}
    if(c->ticks==load_at||save_request==2){if(!snapshot(1))fprintf(stderr,"Load state failed\n");load_at=UINT64_MAX;}
    save_request=0;trace_frame();return !c->exited;
}
#include "host.c"

#if defined(__EMSCRIPTEN__)
EMSCRIPTEN_KEEPALIVE int a64_web_start(void){data_root="/local";host_closed=0;return host_init()&&game_start();}
EMSCRIPTEN_KEEPALIVE int a64_web_tick(void){return game_tick();}
EMSCRIPTEN_KEEPALIVE void a64_web_key(unsigned bit,int down){if(bit<32){if(down)host_web_buttons|=1ull<<bit;else host_web_buttons&=~(1ull<<bit);}}
EMSCRIPTEN_KEEPALIVE unsigned char*a64_web_pixels(void){return machine.framebuffer?a64_pointer(&machine,machine.framebuffer,(uint64_t)machine.width*machine.height*4):NULL;}
EMSCRIPTEN_KEEPALIVE unsigned a64_web_width(void){return machine.width;}
EMSCRIPTEN_KEEPALIVE unsigned a64_web_height(void){return machine.height;}
EMSCRIPTEN_KEEPALIVE int a64_web_save(void){return snapshot(0);}
EMSCRIPTEN_KEEPALIVE int a64_web_load(void){return snapshot(1);}
EMSCRIPTEN_KEEPALIVE int a64_web_failed(void){return machine.failed;}
EMSCRIPTEN_KEEPALIVE const char*a64_web_error(void){return machine.error;}
EMSCRIPTEN_KEEPALIVE const char*a64_web_diagnostics(void){static char data[512];snprintf(data,sizeof data,"{\"failed\":%s,\"audio_buffers\":%u,\"audio_calls\":%u,\"audio_checksum\":%u,\"audio_bytes\":%u,\"audio_device\":%s}",machine.failed?"true":"false",machine.audio_buffers,host_audio_calls,host_audio_checksum,(unsigned)host_audio_bytes,host_audio_available?"true":"false");return data;}
#else
int main(int argc,char**argv){
    const char*script=NULL,*trace=NULL,*capture=NULL;
    for(int i=1;i<argc;i++){
        if(!strcmp(argv[i],"--fast"))fast_mode=1;
        else if(i+1<argc&&!strcmp(argv[i],"--frames"))max_ticks=strtoull(argv[++i],NULL,0);
        else if(i+1<argc&&!strcmp(argv[i],"--input"))script=argv[++i];
        else if(i+1<argc&&!strcmp(argv[i],"--trace"))trace=argv[++i];
        else if(i+1<argc&&!strcmp(argv[i],"--capture"))capture=argv[++i];
        else if(i+1<argc&&!strcmp(argv[i],"--data-dir"))data_root=argv[++i];
        else if(i+1<argc&&!strcmp(argv[i],"--save-at"))save_at=strtoull(argv[++i],NULL,0);
        else if(i+1<argc&&!strcmp(argv[i],"--load-at"))load_at=strtoull(argv[++i],NULL,0);
        else if(i+1<argc&&!strcmp(argv[i],"--seed-time"))fixed_epoch=strtoull(argv[++i],NULL,0);
        else {fprintf(stderr,"Unknown or incomplete argument: %s\n",argv[i]);return 2;}
    }
#if defined(A64_HEADLESS)
    if(!max_ticks){fprintf(stderr,"Headless verification requires --frames\n");return 2;}
#endif
    if(script){FILE*f=fopen(script,"r");if(!f){perror(script);return 2;}unsigned long long tick,buttons;
        while(fscanf(f,"%llu %llx",&tick,&buttons)==2){if(input_count>=8192||(input_count&&tick<input_events[input_count-1].tick)){fprintf(stderr,"Invalid input script\n");return 2;}input_events[input_count++]=(InputEvent){tick,buttons};}if(!feof(f)){fprintf(stderr,"Invalid input script\n");return 2;}fclose(f);}
    if(trace){trace_file=fopen(trace,"w");if(!trace_file){perror(trace);return 2;}}
    if(!host_init()||!game_start()){fprintf(stderr,"Runtime initialization failed\n");return 2;}
    while(game_tick())if(!fast_mode)host_wait();
    if(capture&&machine.framebuffer){FILE*f=fopen(capture,"wb");if(!f){perror(capture);return 2;}fwrite(a64_pointer(&machine,machine.framebuffer,(uint64_t)machine.width*machine.height*4),4,(size_t)machine.width*machine.height,f);fclose(f);}
    if(trace_file)fclose(trace_file);
    printf("{\"status\":\"%s\",\"ticks\":%llu,\"frames\":%llu,\"window\":%s,\"presented\":%u,\"keyboard_events\":%u,\"audio_buffers\":%u,\"audio_calls\":%u,\"audio_checksum\":%u,\"audio_bytes\":%llu,\"audio_device\":%s,\"saves_written\":%u,\"saves_loaded\":%u}\n",machine.failed?"failed":"exited",(unsigned long long)machine.ticks,(unsigned long long)machine.frames,
#if defined(_WIN32) && !defined(A64_HEADLESS)
    "true",
#else
    "false",
#endif
    host_presented,host_keyboard_events,machine.audio_buffers,host_audio_calls,host_audio_checksum,(unsigned long long)host_audio_bytes,host_audio_available?"true":"false",saves_written,saves_loaded);
    if(machine.failed)fprintf(stderr,"%s\n",machine.error);host_shutdown();for(unsigned i=1;i<32;i++)if(guest_files[i])fclose(guest_files[i]);free(machine.mem);return machine.failed?2:0;
}
#endif
