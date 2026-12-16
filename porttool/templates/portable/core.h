/* Shared strict static callback ABI. All instruction decoding happens in Python. */
#include <stdint.h>
#include <stddef.h>
typedef struct { uint32_t r[32],pc,pr,id; unsigned z,n,c,v,t,failed,yielded; } Cpu;
static const char *last_error;
static int fail(Cpu *s,const char *message){s->failed=1;last_error=message;return 0;}
static uint32_t sext(uint32_t v,unsigned bits){if(bits==32)return v;uint32_t sign=1u<<(bits-1);return (v^sign)-sign;}
static uint32_t asr(uint32_t v,unsigned n){if(!n)return v;if(n>=32)return (v&0x80000000u)?0xffffffffu:0;return (v>>n)|((v&0x80000000u)?(~0u<<(32-n)):0);}
static uint32_t arm_shift(uint32_t v,unsigned kind,unsigned n,unsigned carry){
 if(kind==0)return n?v<<n:v;
 if(kind==1)return n?v>>n:0;
 if(kind==2)return asr(v,n?n:32);
 return n?(v>>n)|(v<<(32-n)):(v>>1)|(carry<<31);
}
static uint32_t arm_carry(uint32_t v,unsigned kind,unsigned n,unsigned carry){
 if(kind==0)return n?(v>>(32-n))&1:carry;
 if(kind==1||kind==2)return (v>>((n?n:32)-1))&1;
 return n?(v>>(n-1))&1:v&1;
}
static void nz(Cpu*s,uint32_t v){s->z=v==0;s->n=v>>31;}
static void arithmetic_flags(Cpu*s,uint32_t a,uint32_t b,uint32_t v,unsigned sub){
 nz(s,v);s->c=sub?a>=b:((uint64_t)a+b)>0xffffffffull;
 s->v=((sub?(a^b):~(a^b))&(a^v))>>31;
}
static void m68k_nz(Cpu*s,uint32_t v,unsigned width){unsigned bits=8*width;uint32_t mask=width==4?0xffffffffu:(1u<<bits)-1;s->n=(v>>(bits-1))&1;s->z=(v&mask)==0;s->v=s->c=0;}
static void m68k_flags(Cpu*s,uint32_t a,uint32_t b,uint32_t v,unsigned width,unsigned sub){unsigned bits=8*width;uint64_t mask=width==4?0xffffffffull:(1ull<<bits)-1;a&=(uint32_t)mask;b&=(uint32_t)mask;m68k_nz(s,v,width);s->c=sub?a<b:((uint64_t)a+b)>mask;s->v=((sub?(a^b):~(a^b))&(a^v))>>(bits-1)&1u;}
static uint32_t fingerprint(const void *p,size_t n){const unsigned char*b=p;uint32_t h=2166136261u;while(n--)h=(h^*b++)*16777619u;return h;}
static void bytes_copy(void *dst,const void *src,size_t n){unsigned char*d=dst;const unsigned char*s=src;while(n--)*d++=*s++;}
static void bytes_zero(void *dst,size_t n){unsigned char*d=dst;while(n--)*d++=0;}
static int bytes_equal(const void *a,const void *b,size_t n){const unsigned char*x=a,*y=b;while(n--)if(*x++!=*y++)return 0;return 1;}
#if PLATFORM != 12
static uint32_t rd(Cpu*,uint32_t,unsigned);
static void wr(Cpu*,uint32_t,unsigned,uint32_t);
static void service(Cpu*,unsigned);
static void h_nz(Cpu*s,uint32_t v){s->z=(v&255)==0;s->n=(v>>7)&1;}
static uint32_t h_arithmetic(Cpu*s,uint32_t a,uint32_t b,unsigned sub){unsigned carry=s->c;uint32_t v=sub?a-b-(1-carry):a+b+carry;s->c=sub?a>=b+(1-carry):v>255;s->v=((sub?(a^b):~(a^b))&(a^v))>>7&1;h_nz(s,v);return v&255;}
static void hpush(Cpu*s,uint32_t v){wr(s,0x2100u+(s->r[3]&255),1,v);s->r[3]=(s->r[3]-1)&255;}
static uint32_t hpop(Cpu*s){s->r[3]=(s->r[3]+1)&255;return rd(s,0x2100u+s->r[3],1);}
static void h_mpr(Cpu*,unsigned,unsigned);
#endif
