/* Port Tool's integer AArch64 state/helpers. Generated C contains the code. */
#ifndef PORTTOOL_A64_CPU_H
#define PORTTOOL_A64_CPU_H
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <math.h>
#include <fenv.h>

#define A64_BASE UINT64_C(0x10000000)
#define A64_MEMORY (64u*1024u*1024u)
#define A64_RETURN UINT64_C(0xfffffffffffffff0)
#define A64_BLOCKS 4096

typedef struct { uint64_t address,size; uint32_t used; } A64Allocation;
typedef struct { uint64_t function,argument; } A64ExitAction;
typedef struct {
    uint64_t x[31],sp,pc,base;
    unsigned char v[32][16];
    uint32_t nzcv;
    unsigned char *mem;
    uint64_t heap,buttons,rng,ticks,frames,framebuffer,text_end,loop_budget,wall_epoch;
    uint32_t width,height,format,linear,dirty,yielded,exited,failed;
    uint32_t allocations,audio_initialized,audio_started,audio_buffers;
    uint32_t running_main,exit_count,romfs_mounted;
    uint32_t audio_head,audio_count;
    uint64_t audio_queue[8];
    uint64_t audio_released;
    A64Allocation blocks[A64_BLOCKS];
    A64ExitAction exit_actions[64];
    char error[256];
} A64;

static void a64_fail(A64 *c,const char *message) {
    if(!c->failed) snprintf(c->error,sizeof c->error,"%s (guest PC=0x%llx)",message,(unsigned long long)c->pc);
    c->failed=1;c->exited=1;c->yielded=1;
    /* Memory helpers must never continue with an invalid native pointer. */
}
static unsigned char *a64_pointer(A64 *c,uint64_t address,uint64_t bytes) {
    if(address<c->base || bytes>A64_MEMORY || address-c->base>A64_MEMORY-bytes) {
        a64_fail(c,"guest memory outside mapped region");
        fprintf(stderr,"%s address=0x%llx size=%llu\n",c->error,(unsigned long long)address,(unsigned long long)bytes);
        exit(2);
    }
    return c->mem+(size_t)(address-c->base);
}
static uint64_t a64_load(A64 *c,uint64_t address,unsigned size) {
    unsigned char *p=a64_pointer(c,address,size);uint64_t v=0;
    for(unsigned i=0;i<size;i++)v|=(uint64_t)p[i]<<(8*i);
    return v;
}
static unsigned char*a64_writable(A64*c,uint64_t address,uint64_t bytes){
    unsigned char*p=a64_pointer(c,address,bytes);
    if(bytes&&address<c->text_end){a64_fail(c,"self-modifying executable memory is unsupported");fprintf(stderr,"%s\n",c->error);exit(2);}return p;
}
static void a64_store(A64 *c,uint64_t address,unsigned size,uint64_t value) {
    unsigned char *p=a64_writable(c,address,size);
    for(unsigned i=0;i<size;i++)p[i]=(unsigned char)(value>>(8*i));
}
static int a64_backedge(A64*c){if(!c->loop_budget){a64_fail(c,"compiled loop exceeded boundary budget");return 0;}c->loop_budget--;return 1;}
static uint64_t a64_vget(A64*c,unsigned reg,unsigned offset,unsigned bytes){uint64_t v=0;for(unsigned i=0;i<bytes;i++)v|=(uint64_t)c->v[reg][offset+i]<<(8*i);return v;}
static void a64_vlane(A64*c,unsigned reg,unsigned offset,unsigned bytes,uint64_t value){for(unsigned i=0;i<bytes;i++)c->v[reg][offset+i]=(unsigned char)(value>>(8*i));}
static void a64_vscalar(A64*c,unsigned reg,unsigned bytes,uint64_t value){memset(c->v[reg],0,16);for(unsigned i=0;i<bytes;i++)c->v[reg][i]=(unsigned char)(value>>(8*i));}
static void a64_vload(A64*c,unsigned reg,uint64_t address,unsigned bytes){memset(c->v[reg],0,16);memcpy(c->v[reg],a64_pointer(c,address,bytes),bytes);}
static void a64_vstore(A64*c,unsigned reg,uint64_t address,unsigned bytes){memcpy(a64_writable(c,address,bytes),c->v[reg],bytes);}
static void a64_vdup(A64*c,unsigned reg,unsigned total,unsigned lane,uint64_t value){memset(c->v[reg],0,16);for(unsigned i=0;i<total;i++)c->v[reg][i]=(unsigned char)(value>>(8*(i%lane)));}
static void a64_vlogic(A64*c,unsigned dst,unsigned a,unsigned b,unsigned bytes,unsigned op){
    for(unsigned i=0;i<bytes;i++){unsigned x=c->v[a][i],y=c->v[b][i],d=c->v[dst][i];
        c->v[dst][i]=(unsigned char)(op==0?(x&y):op==1?(x|y):op==2?(x^y):op==3?(x&~y):op==4?(x|~y):op==5?((d&x)|(~d&y)):op==6?((d&~y)|(x&y)):op==7?((d&y)|(x&~y)):~x);}
    if(bytes==8)memset(c->v[dst]+8,0,8);
}
static double a64_fpget(A64*c,unsigned reg,unsigned bits){if(bits==32){float v;memcpy(&v,c->v[reg],4);return v;}double v;memcpy(&v,c->v[reg],8);return v;}
static void a64_fpset(A64*c,unsigned reg,unsigned bits,double value){memset(c->v[reg],0,16);if(bits==32){float v=(float)value;memcpy(c->v[reg],&v,4);}else memcpy(c->v[reg],&value,8);}
static void a64_fpcmp(A64*c,double a,double b){c->nzcv=(isnan(a)||isnan(b))?3:a<b?8:a==b?6:2;}
static uint64_t a64_fpint(double v,unsigned bits,unsigned sign,unsigned mode){
    if(isnan(v))return 0;
    v=mode==0?trunc(v):mode==1?floor(v):mode==2?ceil(v):mode==3?nearbyint(v):round(v);
    if(sign){double limit=ldexp(1.0,(int)bits-1);if(v>=limit)return bits==64?INT64_MAX:INT32_MAX;if(v<=-limit)return bits==64?(uint64_t)INT64_MIN:(uint32_t)INT32_MIN;return (uint64_t)(int64_t)v;}
    if(v<=0)return 0;if(v>=ldexp(1.0,(int)bits))return bits==64?UINT64_MAX:UINT32_MAX;return (uint64_t)v;
}
static uint64_t a64_mulhi(uint64_t a,uint64_t b,unsigned sign){
    uint64_t a0=(uint32_t)a,a1=a>>32,b0=(uint32_t)b,b1=b>>32;
    uint64_t low=a0*b0,t=a1*b0+(low>>32),middle=(uint32_t)t,high=t>>32;
    t=a0*b1+middle;high+=a1*b1+(t>>32);
    if(sign){if(a>>63)high-=b;if(b>>63)high-=a;}return high;
}
static uint64_t a64_mask(unsigned bits) {return bits==64?UINT64_MAX:((UINT64_C(1)<<bits)-1);}
static uint64_t a64_sign(uint64_t value,unsigned bits) {
    uint64_t sign=UINT64_C(1)<<(bits-1);value&=a64_mask(bits);return (value^sign)-sign;
}
static uint64_t a64_ror(uint64_t value,unsigned amount,unsigned bits) {
    value&=a64_mask(bits);amount&=bits-1;
    return amount?((value>>amount)|(value<<(bits-amount)))&a64_mask(bits):value;
}
static void a64_flags_logic(A64 *c,uint64_t value,unsigned bits) {
    value&=a64_mask(bits);c->nzcv=(value>>(bits-1)?8:0)|(value==0?4:0);
}
static uint64_t a64_arithmetic(A64 *c,uint64_t a,uint64_t b,unsigned bits,unsigned carry,unsigned subtract,unsigned flags) {
    uint64_t mask=a64_mask(bits),sign=UINT64_C(1)<<(bits-1);a&=mask;b&=mask;
    uint64_t right=subtract?(~b&mask):b;
    uint64_t sum=(a+right)&mask;unsigned overflow_carry=sum<a;
    uint64_t result=(sum+carry)&mask;overflow_carry|=result<sum;
    unsigned v=subtract?(((a^b)&(a^result)&sign)!=0):(((~(a^b))&(a^result)&sign)!=0);
    if(flags)c->nzcv=((result&sign)?8:0)|(result==0?4:0)|(overflow_carry?2:0)|v;
    return result;
}
static uint64_t a64_flags_add(A64*c,uint64_t a,uint64_t b,unsigned bits){return a64_arithmetic(c,a,b,bits,0,0,1);}
static uint64_t a64_flags_sub(A64*c,uint64_t a,uint64_t b,unsigned bits){return a64_arithmetic(c,a,b,bits,1,1,1);}
static uint64_t a64_carry(A64*c,uint64_t a,uint64_t b,unsigned bits,unsigned sub,unsigned flags){return a64_arithmetic(c,a,b,bits,(c->nzcv>>1)&1,sub,flags);}
static uint64_t a64_div(uint64_t a,uint64_t b,unsigned bits,unsigned is_signed) {
    a&=a64_mask(bits);b&=a64_mask(bits);if(!b)return 0;
    if(!is_signed)return a/b;
    int64_t left=(int64_t)a64_sign(a,bits),right=(int64_t)a64_sign(b,bits);
    if(left==INT64_MIN && right==-1)return (uint64_t)INT64_MIN;
    return (uint64_t)(left/right)&a64_mask(bits);
}
static uint64_t a64_bits(uint64_t value,unsigned bits,unsigned op) {
    value&=a64_mask(bits);uint64_t result=0;
    if(op==0){unsigned n=0;while(n<bits && !(value&(UINT64_C(1)<<(bits-1-n))))n++;return n;}
    if(op==1){for(unsigned i=0;i<bits;i++)result|=((value>>i)&1)<<(bits-1-i);return result;}
    unsigned group=op==3?2:(op==4?4:bits/8);
    for(unsigned i=0;i<bits/8;i++) {unsigned j=(i/group)*group+group-1-i%group;result|=((value>>(i*8))&255)<<(j*8);}
    return result;
}
#endif
