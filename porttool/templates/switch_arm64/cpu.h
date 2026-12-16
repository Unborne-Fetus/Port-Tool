/* Port Tool's integer AArch64 state/helpers. Generated C contains the code. */
#ifndef PORTTOOL_A64_CPU_H
#define PORTTOOL_A64_CPU_H
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>

#define A64_BASE UINT64_C(0x10000000)
#define A64_MEMORY (64u*1024u*1024u)
#define A64_RETURN UINT64_C(0xfffffffffffffff0)
#define A64_BLOCKS 4096

typedef struct { uint64_t address,size; uint32_t used; } A64Allocation;
typedef struct {
    uint64_t x[31],sp,pc,base;
    uint32_t nzcv;
    unsigned char *mem;
    uint64_t heap,buttons,rng,ticks,frames,framebuffer,text_end,loop_budget;
    uint32_t width,height,format,linear,dirty,yielded,exited,failed;
    uint32_t allocations,audio_initialized,audio_started,audio_buffers;
    uint64_t audio_released;
    A64Allocation blocks[A64_BLOCKS];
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
static void a64_store(A64 *c,uint64_t address,unsigned size,uint64_t value) {
    if(address<c->text_end){a64_fail(c,"self-modifying executable memory is unsupported");fprintf(stderr,"%s\n",c->error);exit(2);}
    unsigned char *p=a64_pointer(c,address,size);
    for(unsigned i=0;i<size;i++)p[i]=(unsigned char)(value>>(8*i));
}
static int a64_backedge(A64*c){if(!c->loop_budget){a64_fail(c,"compiled loop exceeded boundary budget");return 0;}c->loop_budget--;return 1;}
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
