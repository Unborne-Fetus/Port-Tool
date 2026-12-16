/* Original DS bitmap and PS1 rectangle/digital-pad peripheral subsets.
   Neither a CPU opcode decoder nor a replacement game lives in this file. */
#define RAM_SIZE (4u*1024u*1024u)
#define VRAM_SIZE (1024u*1024u)
#define RAM_SPAN ((PLATFORM>=3&&PLATFORM<=6)?0x10000u:PLATFORM==2?0x200000u:PLATFORM==7?0x100000u:PLATFORM==11?0x2000u:RAM_SIZE)
typedef struct {
 Cpu cpu[3];unsigned char ram[RAM_SIZE],wram[0x40000],vram[VRAM_SIZE],io[0x1000];
 uint32_t buttons,touch_x,touch_y,touch_down,frames;
 uint32_t gpu_phase,gpu_color,gpu_point,pad_phase,pad_selected,pad_await,pad_result;
 uint32_t spi_phase,spi_command,spi_result,audio_phase,audio_samples,audio_power;
 uint32_t vdp_first,vdp_pending,vdp_address,vdp_code,vdp_regs[24],pad_th,vdp_vblank;
 uint32_t psg_latch,psg_divider[3],psg_volume[4],psg_phase[3];
 uint32_t ng_address,ng_modulo;
 uint32_t display_address,display_stride,display_format,gs_prim,gs_frame,gs_point,gs_phase,gs_color;
 uint32_t firmware_audio_length,firmware_audio_pending;
 int16_t firmware_pcm[800];
 uint32_t pce_vdc_select,pce_vdc_low,pce_vdc[20],pce_vram_address,pce_palette_address,pce_palette_low,pce_joy_select,pce_wave_index,pce_freq,pce_control,pce_channel;
 uint8_t pce_wave[32];uint64_t pce_phase;
 unsigned char snapshot_id[64];
 uint32_t snapshot_checksum;
} Machine;
static Machine machine;
static uint32_t pixels[512*384];
static int16_t pcm[800];
static unsigned screen_w,screen_h;
static uint32_t raw_read(const unsigned char *p,unsigned w,int big){uint32_t v=0;for(unsigned i=0;i<w;i++)v|=(uint32_t)p[i]<<(8*(big?w-1-i:i));return v;}
static void raw_write(unsigned char*p,unsigned w,uint32_t v,int big){for(unsigned i=0;i<w;i++)p[i]=(unsigned char)(v>>(8*(big?w-1-i:i)));}
static uint32_t bus_address(Cpu*s,uint32_t a){
 if((PLATFORM>=3&&PLATFORM<=5)||(PLATFORM==6&&s->id==0))a&=0xffffffu;
 if(PLATFORM==6&&s->id!=0&&a>=0x26000000u&&a<0x26040000u)a-=0x20000000u;
 if(PLATFORM==8&&a>=0x0c000000u&&a<0x0d000000u)a|=0x80000000u;
 return a;
}
static unsigned char *ram_at(uint32_t a,unsigned w){
 if(PLATFORM==8&&a>=0x0c000000u&&a<0x0c400000u)a|=0x80000000u;
 if(a>=RAM_BASE&&a-RAM_BASE<=RAM_SPAN-w)return machine.ram+(a-RAM_BASE);
 if(PLATFORM==1&&a>=0x037f8000u&&a-0x037f8000u<=0x18000u-w)return machine.wram+(a-0x037f8000u);
 if(PLATFORM==6){if(a>=0x26000000u&&a<0x26040000u)a-=0x20000000u;if(a>=0x06000000u&&a-0x06000000u<=sizeof(machine.wram)-w)return machine.wram+(a-0x06000000u);}
 if(PLATFORM==4){if(a<=0x80000u-w)return machine.vram+0x80000+a;if(a>=0x200000u&&a-0x200000u<=sizeof(machine.wram)-w)return machine.wram+(a-0x200000u);if(a>=0x080000u&&a-0x080000u<=sizeof(machine.wram)-w)return machine.wram+(a-0x080000u);}
 return 0;
}
static int text_at(uint32_t a,unsigned w){for(unsigned i=0;i<IMAGE_COUNT;i++)if(images[i].size>=w&&a>=images[i].base&&a-images[i].base<=images[i].size-w)return (int)i+1;return 0;}
static unsigned char *writable_buffer(Cpu*s,uint32_t a,unsigned n){
 if(!n||n>RAM_SPAN)return 0;
 a=bus_address(s,a);
 for(unsigned i=0;i<IMAGE_COUNT;i++)if((uint64_t)a+n>images[i].base&&(uint64_t)a<(uint64_t)images[i].base+images[i].size){fail(s,"ABI write overlaps immutable static text/literals");return 0;}
 return ram_at(a,n);
}
static const unsigned char *readable_buffer(Cpu*s,uint32_t a,unsigned n){
 if(!n||n>RAM_SIZE)return 0;a=bus_address(s,a);int i=text_at(a,n);
 if(i)return images[i-1].data+(a-images[i-1].base);
 for(unsigned j=0;j<IMAGE_COUNT;j++)if((uint64_t)a+n>images[j].base&&(uint64_t)a<(uint64_t)images[j].base+images[j].size)return 0;
 return n<=RAM_SPAN?ram_at(a,n):0;
}
static uint32_t ds_buttons(void){return 0x3ffu&~machine.buttons;}
static uint32_t rd(Cpu*s,uint32_t a,unsigned w){
 if(s->failed)return 0;
 if((w!=1&&w!=2&&w!=4)||(a&(w-1))){fail(s,"Unaligned or invalid bus read");return 0;}
 a=bus_address(s,a);
 int text=text_at(a,w);if(text)return raw_read(images[text-1].data+(a-images[text-1].base),w,BIG_ENDIAN_GUEST);
 unsigned char*p=ram_at(a,w);if(p)return raw_read(p,w,BIG_ENDIAN_GUEST);
 if(PLATFORM==1){
  if(a==0x04000130u&&w==2)return ds_buttons();
  if(a==0x04000136u&&w==2)return (machine.touch_down?0u:64u)|3u;
  if(a==0x040001c2u&&w==1)return machine.spi_result;
  if(a==0x040001c0u&&w==2)return raw_read(machine.io+0x1c0,2,0)&~0x80u;
  if(a>=0x06800000u&&a-0x06800000u<=VRAM_SIZE-w)return raw_read(machine.vram+(a-0x06800000u),w,0);
  if(a>=0x06200000u&&a-0x06200000u<=0x20000u-w)return raw_read(machine.vram+0x40000u+(a-0x06200000u),w,0);
 }else if(PLATFORM==6&&((a>=0x20004020u&&a-0x20004020u<=16u-w)||(a>=0xa15120u&&a-0xa15120u<=16u-w))){return raw_read(machine.io+0x400+(a&15),w,1);
 }else if(PLATFORM==6&&a>=0x20004100u&&a-0x20004100u<=12u-w){return raw_read(machine.io+0x100+(a-0x20004100u),w,1);
 }else if(PLATFORM==7&&a>=0x20100021u&&a<=0x20100061u&&w==1&&(a&1)){return machine.io[0x200+(a-0x20100021u)/2];
 }else if(PLATFORM==7&&a==0x20100063u&&w==1){return 0;
 }else if(PLATFORM==8&&a>=0xa05f6c00u&&a-0xa05f6c00u<=0x20u-w){return raw_read(machine.io+0x200+(a-0xa05f6c00u),w,0);
 }else if(PLATFORM==8&&a>=0xa05f8044u&&a-0xa05f8044u<=0x40u-w){return raw_read(machine.io+(a-0xa05f8044u),w,0);
 }else if(PLATFORM==5&&a==0x300000u&&w==1){unsigned b=255;const unsigned map[8]={6,7,5,4,0,1,8,9};for(unsigned i=0;i<8;i++)if(machine.buttons&(1u<<map[i]))b&=~(1u<<i);return b;
 }else if(PLATFORM==11&&a==0x1000u&&w==1){unsigned b=15;const unsigned dirs[4]={6,4,7,5},buttons[4]={0,1,2,3};const unsigned*map=machine.pce_joy_select?dirs:buttons;for(unsigned i=0;i<4;i++)if(machine.buttons&(1u<<map[i]))b&=~(1u<<i);return b|0x30;
 }else if(PLATFORM==11&&a==0&&w==1){return 0;
 }else if(PLATFORM==9&&a==0x1000a000u&&w==4){return 0;
 }else if(PLATFORM==10&&a>=0x04000000u&&a-0x04000000u<=VRAM_SIZE-w){return raw_read(machine.vram+(a-0x04000000u),w,0);
 }else if(PLATFORM==3||PLATFORM==4||PLATFORM==6){
  if(a==0xa10003u&&w==1){unsigned b=0x3fu;const unsigned high[6]={6,7,5,4,1,0},low[6]={6,7,31,31,0,3};const unsigned*map=machine.pad_th?high:low;
   for(unsigned i=0;i<6;i++)if(map[i]==31||machine.buttons&(1u<<map[i]))b&=~(1u<<i);return b|(machine.pad_th?64u:0);}
  if(a==0xc00004u&&w==2){if(PLATFORM==3&&ENTRY_PROGRAM){machine.vdp_vblank^=1;if(machine.vdp_vblank)s->yielded=1;return machine.vdp_vblank?8u:0u;}return 8u;}
 }else if(PLATFORM==2){
  if(a==0x1f801040u&&w==1&&machine.pad_await){machine.pad_await=0;return machine.pad_result;}
  if(a==0x1f801814u&&w==4)return 0x1c000000u;
 }
 fail(s,"Unimplemented peripheral or memory read");return 0;
}
static int coord(uint32_t v){int n=v&2047;return n>=1024?n-2048:n;}
static void vdp_control(unsigned v){
 if((v&0xc000u)==0x8000u){unsigned reg=(v>>8)&31;if(reg<24)machine.vdp_regs[reg]=v&255;else machine.cpu[0].failed=1;machine.vdp_pending=0;return;}
 if(!machine.vdp_pending){machine.vdp_first=v;machine.vdp_pending=1;}
 else{machine.vdp_address=(machine.vdp_first&0x3fff)|((v&3)<<14);machine.vdp_code=((machine.vdp_first>>14)&3)|((v>>2)&0x3c);machine.vdp_pending=0;}
}
static int vdp_data(unsigned v){unsigned a=machine.vdp_address&65535;
 if(machine.vdp_code==1){machine.vram[a]=v>>8;machine.vram[(a+1)&65535]=v;}
 else if(machine.vdp_code==3){machine.io[0x200+(a&127)]=v>>8;machine.io[0x200+((a+1)&127)]=v;}
 else if(machine.vdp_code==5){machine.io[0x300+(a&127)]=v>>8;machine.io[0x300+((a+1)&127)]=v;}
 else return 0;machine.vdp_address=(a+machine.vdp_regs[15])&65535;return 1;
}
static void psg_write(unsigned v){
 if(v&128){machine.psg_latch=(v>>4)&7;if(machine.psg_latch&1)machine.psg_volume[machine.psg_latch>>1]=v&15;else if(machine.psg_latch<6){unsigned ch=machine.psg_latch>>1;machine.psg_divider[ch]=(machine.psg_divider[ch]&0x3f0)|(v&15);}}
 else if(!(machine.psg_latch&1)&&machine.psg_latch<6){unsigned ch=machine.psg_latch>>1;machine.psg_divider[ch]=(machine.psg_divider[ch]&15)|((v&63)<<4);}
}
static int maple_dma(Cpu*s){
 unsigned address=raw_read(machine.io+0x204,4,0);const unsigned char*p=readable_buffer(s,address,16);
 if(!p||raw_read(p,4,0)!=0x80000001u||raw_read(p+8,4,0)!=0x01002009u||raw_read(p+12,4,0)!=0x01000000u)return fail(s,"Unsupported Maple DMA request");
 unsigned char*out=writable_buffer(s,raw_read(p+4,4,0),16);if(!out)return fail(s,"Maple response outside writable RAM");
 unsigned buttons=65535;const unsigned map[10]={2,1,31,3,7,6,4,5,9,10};for(unsigned i=0;i<10;i++)if(map[i]!=31&&(machine.buttons&(1u<<i)))buttons&=~(1u<<map[i]);
 raw_write(out,4,0x03002008u,0);raw_write(out+4,4,0x01000000u,0);raw_write(out+8,4,buttons,0);raw_write(out+12,4,0x80808080u,0);raw_write(machine.io+0x218,4,0,0);return 1;
}
static int gif_dma(Cpu*s){
 unsigned address=raw_read(machine.io+0x210,4,0),qwc=raw_read(machine.io+0x220,4,0);const unsigned char*p=readable_buffer(s,address,16);
 if(!p||!qwc||qwc>65)return fail(s,"Invalid GIF DMA mapping");
 unsigned tag=raw_read(p,4,0),high=raw_read(p+4,4,0),loops=tag&0x7fff;
 if(qwc!=loops+1||high!=0x10000000u||raw_read(p+8,4,0)!=0x0eu||raw_read(p+12,4,0)!=0)return fail(s,"Only PACKED A+D GIF packets are supported");
 for(unsigned i=0;i<loops;i++){
  p=readable_buffer(s,address+16*(i+1),16);if(!p)return fail(s,"GIF packet leaves RAM");
  unsigned value=raw_read(p,4,0),reg=raw_read(p+8,4,0);if(raw_read(p+12,4,0))return fail(s,"Invalid GIF A+D register");
  if(reg==0){if(value!=6)return fail(s,"Only untextured GS sprites are supported");machine.gs_prim=value;machine.gs_phase=0;}
  else if(reg==0x4c){if(value!=0x00050000u)return fail(s,"Only a 320-wide PSMCT32 GS framebuffer is supported");machine.gs_frame=1;}
  else if(reg==1)machine.gs_color=value&0xffffffu;
  else if(reg==5){if(machine.gs_prim!=6||!machine.gs_frame)return fail(s,"GS sprite state is incomplete");
   if(!machine.gs_phase){machine.gs_point=value;machine.gs_phase=1;}
   else{unsigned x0=(machine.gs_point&65535)>>4,y0=machine.gs_point>>20,x1=(value&65535)>>4,y1=value>>20;for(unsigned y=y0;y<y1&&y<240;y++)for(unsigned x=x0;x<x1&&x<320;x++)raw_write(machine.vram+4*(y*320+x),4,0xff000000u|machine.gs_color,0);machine.gs_phase=0;}
  }else return fail(s,"Unsupported GS register in GIF packet");
 }
 return 1;
}
static void pce_vdc_data(Cpu*s,unsigned value){unsigned reg=machine.pce_vdc_select;
 if(reg>=20){fail(s,"Unsupported VDC register");return;}
 if(reg==2){raw_write(machine.vram+2*(machine.pce_vram_address&32767),2,value,0);unsigned mode=machine.pce_vdc[5]>>11&3;const unsigned inc[4]={1,32,64,128};machine.pce_vram_address=(machine.pce_vram_address+inc[mode])&32767;}
 else{machine.pce_vdc[reg]=value;if(reg==0)machine.pce_vram_address=value&32767;}
}
static void h_mpr(Cpu*s,unsigned mask,unsigned value){if((mask!=1||value!=255)&&(mask!=2||value!=248))fail(s,"HuCard bank change requires a separate reviewed static map");}
static void wr(Cpu*s,uint32_t a,unsigned w,uint32_t v){
 if(s->failed)return;
 if((w!=1&&w!=2&&w!=4)||(a&(w-1))){fail(s,"Unaligned or invalid bus write");return;}
 a=bus_address(s,a);
 /* Reject even partial writes overlapping immutable translated instructions. */
 for(unsigned i=0;i<IMAGE_COUNT;i++)if((uint64_t)a+w>images[i].base&&(uint64_t)a<images[i].base+images[i].size){fail(s,"Write to immutable static text/literal region");return;}
 unsigned char*p=ram_at(a,w);if(p){raw_write(p,w,v,BIG_ENDIAN_GUEST);return;}
 if(PLATFORM==1){
  if(a==0x040001c2u&&w==1){if((raw_read(machine.io+0x1c0,2,0)&0x8b00)!=0x8a00){fail(s,"Touch ADC needs enabled, held SPI device 2");return;}if(v&128){if(v!=0xd0&&v!=0x90){fail(s,"Unsupported touch ADC command");return;}machine.spi_command=v;machine.spi_phase=0;machine.spi_result=0;}else{unsigned value=(machine.spi_command&0x70)==0x50?machine.touch_x*16u:machine.touch_y*16u;machine.spi_result=machine.spi_phase==0?value>>5:machine.spi_phase==1?(value<<3)&255:0;machine.spi_phase++;}return;}
  if(a==0x04000304u&&w==2&&s->id==1){machine.audio_power=v;return;}
  if((a==0x04000000u&&w==4)||(a>=0x04000240u&&a<=0x04000243u&&w==1)||(a==0x04000304u&&w==2)||(a==0x040001c0u&&w==2)||(a>=0x04000400u&&a-0x04000400u<=16u-w)||(a==0x04000500u&&w==2)){raw_write(machine.io+(a-0x04000000u),w,v,0);return;}
  if((a==0x04001000u&&w==4)||(a==0x0400100cu&&w==2)||(a>=0x04001020u&&a-0x04001020u<=16u-w)){raw_write(machine.io+0x800u+(a-0x04001000u),w,v,0);return;}
  if(a>=0x06800000u&&a-0x06800000u<=VRAM_SIZE-w){raw_write(machine.vram+(a-0x06800000u),w,v,0);return;}
  if(a>=0x06200000u&&a-0x06200000u<=0x20000u-w){raw_write(machine.vram+0x40000u+(a-0x06200000u),w,v,0);return;}
 }else if(PLATFORM==6&&((a>=0x20004020u&&a-0x20004020u<=16u-w)||(a>=0xa15120u&&a-0xa15120u<=16u-w))){raw_write(machine.io+0x400+(a&15),w,v,1);return;
 }else if(PLATFORM==6&&a>=0x20004100u&&a-0x20004100u<=12u-w){raw_write(machine.io+0x100+(a-0x20004100u),w,v,1);return;
 }else if(PLATFORM==6&&a>=0x24000000u&&a-0x24000000u<=0x20000u-w){raw_write(machine.vram+(a-0x24000000u),w,v,1);return;
 }else if(PLATFORM==7){
  if(a>=0x25e00000u&&a-0x25e00000u<=0x80000u-w){raw_write(machine.vram+(a-0x25e00000u),w,v,1);return;}
  if(a>=0x25f80000u&&a-0x25f80000u<=0x100u-w){raw_write(machine.io+(a-0x25f80000u),w,v,1);return;}
  if(a>=0x20100001u&&a<=0x2010001fu&&w==1&&(a&1)){
   machine.io[0x300+(a-0x20100001u)/2]=v;
   if(a==0x2010001fu){if(v!=0x10||machine.io[0x300]!=0||machine.io[0x301]!=8||machine.io[0x302]!=0xf0){fail(s,"Unsupported SMPC INTBACK request");return;}
    unsigned b=255;const unsigned map[8]={6,7,5,4,1,0,0,3};for(unsigned i=0;i<8;i++)if(machine.buttons&(1u<<map[i]))b&=~(1u<<i);
    machine.io[0x200]=0xf1;machine.io[0x201]=2;machine.io[0x202]=b;machine.io[0x203]=255;machine.io[0x204]=0xf0;}
   return;
  }
  if(a==0x20100063u&&w==1&&v==1)return;
 }else if(PLATFORM==8){
  if(a>=0xa5000000u&&a-0xa5000000u<=VRAM_SIZE-w){raw_write(machine.vram+(a-0xa5000000u),w,v,0);return;}
  if(a>=0xa05f8044u&&a-0xa05f8044u<=0x40u-w){raw_write(machine.io+(a-0xa05f8044u),w,v,0);return;}
  if(a>=0xa05f6c00u&&a-0xa05f6c00u<=0x20u-w){raw_write(machine.io+0x200+(a-0xa05f6c00u),w,v,0);if(a==0xa05f6c18u&&v==1)maple_dma(s);return;}
 }else if(PLATFORM==11){
  if(w!=1){fail(s,"HuC6280 peripherals require byte accesses");return;}
  if(a==0){machine.pce_vdc_select=v&31;return;}
  if(a==2){machine.pce_vdc_low=v;return;}if(a==3){pce_vdc_data(s,machine.pce_vdc_low|(v<<8));return;}
  if(a==0x402){machine.pce_palette_address=(machine.pce_palette_address&256)|(v&255);return;}
  if(a==0x403){machine.pce_palette_address=(machine.pce_palette_address&255)|((v&1)<<8);return;}
  if(a==0x404){machine.pce_palette_low=v;return;}
  if(a==0x405){raw_write(machine.vram+0x40000+2*machine.pce_palette_address,2,machine.pce_palette_low|((v&1)<<8),0);machine.pce_palette_address=(machine.pce_palette_address+1)&511;return;}
  if(a==0x1000){machine.pce_joy_select=v&1;return;}
  if(a==0x800){if(v){fail(s,"Only PSG channel 0 is implemented");return;}machine.pce_channel=0;return;}
  if(a==0x801||a==0x805){if(v!=255){fail(s,"Only full-balance PSG output is implemented");return;}return;}
  if(a==0x802){machine.pce_freq=(machine.pce_freq&0xf00)|(v&255);return;}
  if(a==0x803){machine.pce_freq=(machine.pce_freq&255)|((v&15)<<8);return;}
  if(a==0x804){if(v&64){fail(s,"PSG direct D/A is unsupported");return;}machine.pce_control=v;if(!(v&128))machine.pce_wave_index=0;return;}
  if(a==0x806&&!(machine.pce_control&128)){machine.pce_wave[machine.pce_wave_index++&31]=v&31;return;}
 }else if(PLATFORM==9){
  if(a>=0x1000a000u&&a-0x1000a000u<=0x30u-w){raw_write(machine.io+0x200+(a-0x1000a000u),w,v,0);if(a==0x1000a000u){if(v!=0x101u){fail(s,"Only GIF normal-mode DMA is supported");return;}gif_dma(s);}return;}
  if(a==0x1000e000u&&w==4&&v==1)return;
 }else if(PLATFORM==10&&a>=0x04000000u&&a-0x04000000u<=VRAM_SIZE-w){raw_write(machine.vram+(a-0x04000000u),w,v,0);return;
 }else if(PLATFORM==5){
  if(a==0x3c0000u&&w==2){machine.ng_address=v&65535;return;}
  if(a==0x3c0002u&&w==2){raw_write(machine.vram+2*machine.ng_address,2,v,1);machine.ng_address=(machine.ng_address+machine.ng_modulo)&65535;return;}
  if(a==0x3c0004u&&w==2){machine.ng_modulo=v;return;}
  if(a>=0x400000u&&a-0x400000u<=0x2000u-w){raw_write(machine.vram+0x40000+(a-0x400000u),w,v,1);return;}
  if(a==0x3a001bu&&w==1)return;
 }else if(PLATFORM==3||PLATFORM==4||PLATFORM==6){
  if(a==0xa10009u&&w==1&&v==0x40)return;
  if(a==0xa10003u&&w==1){machine.pad_th=!!(v&64);return;}
  if(a==0xc00011u&&w==1){psg_write(v);return;}
  if(PLATFORM!=6&&a==0xc00004u&&(w==2||w==4)){if(w==4)vdp_control(v>>16);vdp_control(v&65535);return;}
  if(PLATFORM!=6&&a==0xc00000u&&(w==2||w==4)){if(w==4&&!vdp_data(v>>16)){fail(s,"Unsupported VDP access code");return;}if(!vdp_data(v&65535))fail(s,"Unsupported VDP access code");return;}
 }else if(PLATFORM==2){
  if(a==0x1f80104au&&w==2&&(v==0||v==3)){machine.pad_selected=v!=0;machine.pad_phase=machine.pad_await=0;return;}
  if(a==0x1f801040u&&w==1){
   const unsigned char commands[5]={1,0x42,0,0,0};unsigned phase=machine.pad_phase;
   unsigned buttons=0xffffu;const unsigned map[10]={14,13,3,0,5,7,4,6,10,11};for(unsigned i=0;i<10;i++)if(machine.buttons&(1u<<i))buttons&=~(1u<<map[i]);
   if(!machine.pad_selected||machine.pad_await||phase>=5||v!=commands[phase]){fail(s,"Unsupported PS1 controller transaction");return;}
   const unsigned char reply[5]={255,0x41,0x5a,(unsigned char)buttons,(unsigned char)(buttons>>8)};
   machine.pad_result=reply[phase];machine.pad_await=1;machine.pad_phase++;return;
  }
  if(a==0x1f801810u&&w==4){
   if(!machine.gpu_phase){if(v>>24!=0x60u){fail(s,"Unsupported PS1 GP0 command");return;}machine.gpu_color=v&0xffffffu;}
   else if(machine.gpu_phase==1)machine.gpu_point=v;
   else{int x=coord(machine.gpu_point),y=coord(machine.gpu_point>>16);unsigned width=v&1023,height=(v>>16)&511;uint32_t c=machine.gpu_color;unsigned color=((c&255)>>3)|(((c>>8)&255)>>3)<<5|(((c>>16)&255)>>3)<<10;
    for(unsigned yy=0;yy<height;yy++)for(unsigned xx=0;xx<width;xx++){int px=x+(int)xx,py=y+(int)yy;if(px>=0&&px<320&&py>=0&&py<240)raw_write(machine.vram+2*(py*320+px),2,color,0);}}
   machine.gpu_phase=(machine.gpu_phase+1)%3;return;
  }
  if(a==0x1f801814u&&w==4&&v==0){machine.gpu_phase=0;return;}
 }
 fail(s,"Unimplemented peripheral or memory write");
}
static void service(Cpu*s,unsigned id){uint32_t*r=s->r;unsigned char*p;
 if(PLATFORM==10&&id==1){if(r[5]!=1||(p=writable_buffer(s,r[4],16))==0){fail(s,"Only one PSP control sample in writable RAM is supported");return;}bytes_zero(p,16);raw_write(p,4,machine.frames,0);
  unsigned b=0;const unsigned map[10]={14,13,0,3,5,7,4,6,9,8};for(unsigned i=0;i<10;i++)if(machine.buttons&(1u<<i))b|=1u<<map[i];raw_write(p+4,4,b,0);p[8]=p[9]=128;r[2]=1;return;}
 if(PLATFORM==10&&id==2){if(r[4]<0x04000000u||r[4]-0x04000000u>VRAM_SIZE-512*272*4||r[5]!=512||r[6]!=3||r[7]>1){fail(s,"Unsupported PSP framebuffer configuration");return;}machine.display_address=r[4]-0x04000000u;machine.display_stride=r[5];machine.display_format=r[6];r[2]=0;return;}
 if(PLATFORM==10&&id==3){if((r[4]!=0&&r[4]!=0xffffffffu)||!r[5]||r[5]>800||r[5]%64||r[6]!=0x10){fail(s,"Only one mono PSP PCM16 channel is supported");return;}machine.firmware_audio_length=r[5];r[2]=0;return;}
 if(PLATFORM==10&&id==4){unsigned n=machine.firmware_audio_length;const unsigned char*samples=readable_buffer(s,r[7],n*2);if(r[4]||r[5]>0x8000||r[6]>0x8000||!n||!samples){fail(s,"Unsupported PSP audio output buffer");return;}unsigned volume=(r[5]+r[6])/2;for(unsigned i=0;i<n;i++)machine.firmware_pcm[i]=(int16_t)((int16_t)raw_read(samples+2*i,2,0)*(int)volume/32768);machine.firmware_audio_pending=n;r[2]=n;return;}
 if(PLATFORM==9&&id==5){if(r[4]||r[5]||(p=writable_buffer(s,r[6],32))==0){fail(s,"Only PS2 port 0 slot 0 padRead into writable RAM is supported");return;}bytes_zero(p,32);p[1]=0x70;unsigned buttons=65535;const unsigned map[10]={14,13,0,3,5,7,4,6,11,10};for(unsigned i=0;i<10;i++)if(machine.buttons&(1u<<i))buttons&=~(1u<<map[i]);raw_write(p+2,2,buttons,0);p[4]=p[5]=p[6]=p[7]=128;r[2]=1;return;}
 fail(s,"No firmware service binding for this input");
}
static uint32_t rgb555(unsigned c){unsigned r=c&31,g=(c>>5)&31,b=(c>>10)&31;return 0xff000000u|((r*255/31))|((g*255/31)<<8)|((b*255/31)<<16);}
static uint32_t genesis_color(unsigned index){unsigned c=raw_read(machine.io+0x200+2*(index&63),2,1);return 0xff000000u|(((c>>1)&7)*255/7)|((((c>>5)&7)*255/7)<<8)|((((c>>9)&7)*255/7)<<16);}
static unsigned genesis_dot(unsigned attr,unsigned x,unsigned y){if(attr&0x800)x=7-x;if(attr&0x1000)y=7-y;unsigned a=((attr&2047)*32+4*y+x/2)&65535;unsigned c=(machine.vram[a]>>(x&1?0:4))&15;return c?c+((attr>>13)&3)*16:0;}
static void genesis_render(void){
 screen_w=machine.vdp_regs[12]&1?320:256;screen_h=224;
 unsigned table=(machine.vdp_regs[2]&0x38)<<10,width=32u<<(machine.vdp_regs[16]&3);if(width>128)width=32;
 for(unsigned y=0;y<screen_h;y++)for(unsigned x=0;x<screen_w;x++){unsigned attr=raw_read(machine.vram+((table+2*((y/8)*width+x/8))&65535),2,1);unsigned c=genesis_dot(attr,x&7,y&7);pixels[y*screen_w+x]=genesis_color(c?c:machine.vdp_regs[7]&63);}
 static unsigned char covered[320*224];bytes_zero(covered,sizeof covered);
 unsigned sat=(machine.vdp_regs[5]&127)<<9,link=0;
 for(unsigned count=0;count<80;count++){unsigned a=(sat+link*8)&65535;int sy=(int)(raw_read(machine.vram+a,2,1)&511)-128;unsigned size=raw_read(machine.vram+a+2,2,1),attr=raw_read(machine.vram+a+4,2,1);int sx=(int)(raw_read(machine.vram+a+6,2,1)&511)-128;unsigned sw=((size>>10)&3)+1,sh=((size>>8)&3)+1;
  for(unsigned y=0;y<8*sh;y++)for(unsigned x=0;x<8*sw;x++){int px=sx+(int)x,py=sy+(int)y;if(px<0||px>=(int)screen_w||py<0||py>=(int)screen_h)continue;unsigned tile=(attr&~2047u)|((attr+(x/8)*sh+y/8)&2047);unsigned c=genesis_dot(tile,x&7,y&7);unsigned pos=py*screen_w+px;if(c&&!covered[pos]){pixels[pos]=genesis_color(c);covered[pos]=1;}}
  link=size&127;if(!link)break;
 }
}
static int render(void){
 if(PLATFORM==11){if((machine.pce_vdc[5]&192)!=128){last_error="Only VDC background tile display is implemented";return 0;}screen_w=256;screen_h=224;unsigned columns=32u<<((machine.pce_vdc[9]>>4)&3);if(columns>128)columns=128;unsigned rows=machine.pce_vdc[9]&64?64:32;
  for(unsigned y=0;y<224;y++)for(unsigned x=0;x<256;x++){unsigned xx=(x+machine.pce_vdc[7])%(columns*8),yy=(y+machine.pce_vdc[8])%(rows*8);unsigned attr=raw_read(machine.vram+2*(((yy/8)*columns+xx/8)&32767),2,0),tile=(attr&4095)*16;unsigned lo=raw_read(machine.vram+2*((tile+(yy&7))&32767),2,0),hi=raw_read(machine.vram+2*((tile+8+(yy&7))&32767),2,0),shift=7-(xx&7);unsigned c=((lo>>shift)&1)|(((lo>>(shift+8))&1)<<1)|(((hi>>shift)&1)<<2)|(((hi>>(shift+8))&1)<<3);unsigned color=raw_read(machine.vram+0x40000+2*((attr>>12)*16+c),2,0);pixels[y*256+x]=0xff000000u|((color>>3)&7)*255/7|((((color>>6)&7)*255/7)<<8)|(((color&7)*255/7)<<16);}return 1;}
 if(PLATFORM==9){if(!machine.gs_frame){last_error="GS framebuffer has not been configured";return 0;}screen_w=320;screen_h=240;for(unsigned i=0;i<320*240;i++)pixels[i]=raw_read(machine.vram+4*i,4,0);return 1;}
 if(PLATFORM==10){if(machine.display_stride!=512||machine.display_format!=3){last_error="PSP framebuffer has not been configured";return 0;}screen_w=480;screen_h=272;for(unsigned y=0;y<272;y++)for(unsigned x=0;x<480;x++)pixels[y*480+x]=raw_read(machine.vram+machine.display_address+4*(y*512+x),4,0)|0xff000000u;return 1;}
 if(PLATFORM==5){screen_w=320;screen_h=224;const unsigned offset[4]={16,24,0,8};
  for(unsigned y=0;y<224;y++)for(unsigned x=0;x<320;x++){unsigned attr=raw_read(machine.vram+2*(0x7000+(x/8)*32+y/8),2,1),tile=attr&4095,a=tile*32+(y&7)+offset[(x&7)/2];unsigned c=machine.vram[0x80000+a];c=(c>>((x&1)*4))&15;unsigned pal=raw_read(machine.vram+0x40000+2*((attr>>12)*16+c),2,1);unsigned r=((pal>>8)&15)*2+((pal>>14)&1),g=((pal>>4)&15)*2+((pal>>13)&1),b=(pal&15)*2+((pal>>12)&1);pixels[y*320+x]=0xff000000u|r*255/31|(g*255/31<<8)|(b*255/31<<16);}return 1;}
 if(PLATFORM==6){unsigned mode=raw_read(machine.io+0x100,2,1);if((mode&3)!=2){last_error="Only 32X direct-color mode is supported";return 0;}screen_w=320;screen_h=mode&64?240:224;
  for(unsigned y=0;y<screen_h;y++){unsigned offset=2*raw_read(machine.vram+2*y,2,1);if(offset>0x20000u-640){last_error="32X line table outside framebuffer";return 0;}for(unsigned x=0;x<320;x++)pixels[y*320+x]=rgb555(raw_read(machine.vram+offset+2*x,2,1));}return 1;}
 if(PLATFORM==7){if(!(raw_read(machine.io,2,1)&0x8000)||raw_read(machine.io+0x20,2,1)!=1||raw_read(machine.io+0x28,2,1)!=0x32){last_error="Only Saturn NBG0 512x256 direct-color bitmap is supported";return 0;}screen_w=320;screen_h=224;for(unsigned y=0;y<224;y++)for(unsigned x=0;x<320;x++)pixels[y*320+x]=rgb555(raw_read(machine.vram+2*(y*512+x),2,1));return 1;}
 if(PLATFORM==8){if(raw_read(machine.io,4,0)!=5){last_error="Only Dreamcast RGB565 framebuffer display is supported";return 0;}unsigned config=raw_read(machine.io+0x18,4,0),stride=((config&1023)+1)*4,rows=((config>>10)&1023)+1,base=raw_read(machine.io+0xc,4,0);if(stride!=640||rows!=240||base>VRAM_SIZE-640*240){last_error="Unsupported Dreamcast framebuffer layout";return 0;}screen_w=320;screen_h=240;
  for(unsigned i=0;i<320*240;i++){unsigned c=raw_read(machine.vram+base+2*i,2,0);pixels[i]=0xff000000u|(((c>>11)&31)*255/31)|((((c>>5)&63)*255/63)<<8)|((c&31)*255/31<<16);}return 1;}
 if(PLATFORM==3||PLATFORM==4){if(!(machine.vdp_regs[1]&64)){last_error="Genesis display disabled";return 0;}genesis_render();return 1;}
 screen_w=PLATFORM==1?256:320;screen_h=PLATFORM==1?384:240;
 if(PLATFORM==1){
  unsigned control=raw_read(machine.io,4,0),bank=(control>>18)&3;
  if((control&~0xc0000u)!=0x20000u||machine.io[0x240+bank]!=0x80||(raw_read(machine.io+0x304,2,0)&0x8203)!=0x8203){last_error="Only DS LCDC bitmap on upper LCD with both 2D engines powered is supported";return 0;}
  for(unsigned i=0;i<256*192;i++)pixels[i]=rgb555(raw_read(machine.vram+bank*0x20000u+2*i,2,0));
  unsigned sub=raw_read(machine.io+0x800,4,0);
  if(sub!=0x10405u||raw_read(machine.io+0x80c,2,0)!=0x4084u||machine.io[0x242]!=0x84||raw_read(machine.io+0x820,4,0)!=0x100u||raw_read(machine.io+0x824,4,0)!=0x01000000u||raw_read(machine.io+0x828,4,0)||raw_read(machine.io+0x82c,4,0)){last_error="Only identity-affine DS sub BG2 256x256 direct-color bitmap is supported";return 0;}
  for(unsigned y=0;y<192;y++)for(unsigned x=0;x<256;x++){
   unsigned c=0;if((sub&0x10407u)==0x10405u){c=raw_read(machine.vram+0x40000u+2*(y*256+x),2,0);if(!(c&0x8000))c=0;}
   pixels[(y+192)*256+x]=rgb555(c);
  }
 }else for(unsigned i=0;i<320*240;i++)pixels[i]=rgb555(raw_read(machine.vram+2*i,2,0));
 return 1;
}
static unsigned mix_audio(void){
 /* DS channel 0: one-shot/looped signed PCM16, timer-derived sample rate.
    The ARM7 program, not this host, chooses the samples and starts the voice. */
 unsigned count=0;
 if(PLATFORM==11){if((machine.pce_control&128)&&machine.pce_freq){uint64_t period=(uint64_t)44100*machine.pce_freq*32;for(unsigned i=0;i<735;i++){machine.pce_phase=(machine.pce_phase+3579545u)%period;unsigned index=(unsigned)(machine.pce_phase/(44100u*machine.pce_freq));pcm[count++]=(int16_t)(((int)machine.pce_wave[index]-16)*(int)(machine.pce_control&31)*16);}}machine.audio_samples+=count;return count;}
 if(PLATFORM==10){count=machine.firmware_audio_pending;if(count>800){machine.cpu[0].failed=1;last_error="Invalid firmware PCM buffer";return 0;}bytes_copy(pcm,machine.firmware_pcm,count*2);machine.firmware_audio_pending=0;machine.audio_samples+=count;return count;}
 if(PLATFORM==1){
  unsigned cnt=raw_read(machine.io+0x400,4,0);
  if(cnt&0x80000000u){
   if(!(machine.audio_power&1)||(raw_read(machine.io+0x500,2,0)&0x807f)!=0x807f){last_error="DS PCM needs powered audio and enabled master volume";machine.cpu[0].failed=1;return 0;}
   unsigned format=(cnt>>29)&3;if(format!=1){last_error="Only DS signed PCM16 audio is supported";machine.cpu[0].failed=1;return 0;}
   unsigned source=raw_read(machine.io+0x404,4,0),timer=raw_read(machine.io+0x408,2,0),length=raw_read(machine.io+0x40c,4,0)*2;
   unsigned rate=16756991u/(65536u-timer),volume=cnt&127;unsigned loop=(cnt>>27)&3;
   if(!length||length>65536u||!rate){last_error="Invalid DS PCM channel";machine.cpu[0].failed=1;return 0;}
   for(unsigned i=0;i<735;i++){
    unsigned index=(unsigned)((uint64_t)machine.audio_phase*rate/44100u);
    if(index>=length){if(loop==1){machine.audio_phase=0;index=0;}else{cnt&=~0x80000000u;raw_write(machine.io+0x400,4,cnt,0);break;}}
    const unsigned char *p=readable_buffer(&machine.cpu[1],source+2*index,2);if(!p){last_error="DS PCM outside mapped memory";machine.cpu[0].failed=1;break;}
    pcm[count++]=(int16_t)((int16_t)raw_read(p,2,0)*(int)volume/127);machine.audio_phase++;
   }
  }
 }else if(PLATFORM==3||PLATFORM==4||PLATFORM==6){for(unsigned i=0;i<735;i++){int sample=0;for(unsigned ch=0;ch<3;ch++){unsigned divider=machine.psg_divider[ch],volume=machine.psg_volume[ch];if(divider&&volume<15){unsigned period=32u*divider;machine.psg_phase[ch]=(machine.psg_phase[ch]+3579545u)%(44100u*period);sample+=(machine.psg_phase[ch]<22050u*period?1:-1)*(int)(15-volume)*500;}}pcm[count++]=(int16_t)sample;}}
 machine.audio_samples+=count;return count;
}
