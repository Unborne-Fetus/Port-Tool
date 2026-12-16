/* Sega CD boot extraction fixture: separate static CPU contexts, simple
 * synthetic shared memory. Not a Sega CD device bus or BIOS implementation. */
#include "m68k_step.h"
#include "ip.h"
#include "sp.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>

typedef struct {uint16_t request,response;} Shared;
typedef struct {uint32_t base; size_t len; uint8_t bytes[512]; Shared *shared;} Fixture;
static M68kStepBusResult fetch(void *p,uint32_t address,uint16_t *v){
    Fixture *f=p;
    if (address<f->base || address-f->base+1>=f->len) return M68K_BUS_FAULT;
    size_t n=address-f->base;
    *v=(uint16_t)((f->bytes[n]<<8)|f->bytes[n+1]);return M68K_BUS_OK;
}
static M68kStepBusResult rd(void *p,uint32_t address,uint16_t *v){
    Fixture *f=p;
    if(address==0x3000){*v=f->shared->request;return M68K_BUS_OK;}
    return M68K_BUS_FAULT;
}
static M68kStepBusResult wr(void *p,uint32_t address,uint16_t v){
    Fixture *f=p;
    if(address==0x3000){f->shared->request=v;return M68K_BUS_OK;}
    if(address==0x3002){f->shared->response=v;return M68K_BUS_OK;}
    return M68K_BUS_FAULT;
}
static const M68kStepEntry *at(const M68kStepModule *m,uint32_t pc){
    for(size_t i=0;i<m->count;i++)if(m->entries[i].pc==pc)return &m->entries[i];
    return 0;
}
static int read_fixture(Fixture *f,const char* path){
    FILE* in=fopen(path,"rb");if(!in)return 0;
    f->len=fread(f->bytes,1,sizeof(f->bytes),in);
    int good=feof(in)&&!ferror(in)&&f->len!=0;
    fclose(in);return good;
}
int main(int argc,char**argv){
    assert(argc==3);
    Shared state={0};
    Fixture a={.base=0x1000,.shared=&state},b={.base=0x2000,.shared=&state};
    assert(read_fixture(&a,argv[1])&&read_fixture(&b,argv[2]));
    assert(ip_bind_image(a.bytes,a.len)&&sp_bind_image(b.bytes,b.len));
    const M68kStepBus bus={.fetch16=fetch,.read16=rd,.write16=wr};
    M68kStepContext main_cpu,sub_cpu;
    m68k_step_init(&main_cpu,&bus,&a);m68k_step_init(&sub_cpu,&bus,&b);
    main_cpu.state.regs.PC=a.base;sub_cpu.state.regs.PC=b.base;
    assert(m68k_step_execute(&main_cpu,at(&ip_module,main_cpu.state.regs.PC))==M68K_STEP_OK);
    assert(m68k_step_execute(&main_cpu,at(&ip_module,main_cpu.state.regs.PC))==M68K_STEP_OK);
    assert(state.request==12&&state.response==0&&sub_cpu.state.instructions==0);
    for(unsigned i=0;i<3;i++){
        assert(m68k_step_execute(&sub_cpu,at(&sp_module,sub_cpu.state.regs.PC))==M68K_STEP_OK);
    }
    assert(state.response==14&&main_cpu.state.regs.D[0]==12&&sub_cpu.state.regs.D[0]==14);
    assert(m68k_step_execute(&main_cpu,at(&ip_module,main_cpu.state.regs.PC))==M68K_STEP_OK);
    a.bytes[1]^=1;
    assert(m68k_step_execute(&main_cpu,at(&ip_module,main_cpu.state.regs.PC))==M68K_STEP_MISS);
    assert(state.request==12&&state.response==14&&main_cpu.state.instructions==3);
    puts("main wrote 12; sub replied 14; modified instruction rejected");
}
