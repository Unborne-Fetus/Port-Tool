/* Original BIOS-free TMS9918A/controller/PSG subset. Static Z80 code below. */
@CPU@
typedef struct {
 Cpu cpu[1];PortToolZ80 z80;
 uint8_t ram[1024],vram[16384],reg[8],status,latch,lo,read_latch,controller;
 uint16_t address,tone[3];
 uint8_t volume[4],psg_latch;
 uint32_t buttons,touch_x,touch_y,touch_down,frames,phase[3];
 uint64_t next_frame;
 unsigned char snapshot_id[64];uint32_t snapshot_checksum;
} Machine;
static Machine machine;
static unsigned screen_w,screen_h;
static uint32_t pixels[256*192];
static int16_t pcm[800];
static uint8_t cv_read(void*bus,uint16_t a){(void)bus;
 if(a>=0x8000&&a-0x8000<sizeof image_0)return image_0[a-0x8000];
 if(a>=0x6000&&a<0x8000)return machine.ram[a&1023];
 fail(&machine.cpu[0],"ColecoVision BIOS or unmapped memory read");return 255;
}
static void cv_write(void*bus,uint16_t a,uint8_t v){(void)bus;
 if(a>=0x6000&&a<0x8000){machine.ram[a&1023]=v;return;}
 fail(&machine.cpu[0],"ColecoVision ROM write, banking or expansion memory unsupported");
}
static uint8_t cv_port_read(void*bus,uint16_t p){(void)bus;p&=255;
 if((p&0xe0)==0xa0){machine.latch=0;
  if(p&1){uint8_t value=machine.status;machine.status=0;return value;}
  uint8_t value=machine.read_latch;machine.read_latch=machine.vram[machine.address];machine.address=(machine.address+1)&16383;return value;
 }
 if((p&0xe0)==0xe0){if(p&2)return 255;unsigned v=127;
  if(machine.controller){if(machine.buttons&64)v&=~1u;if(machine.buttons&16)v&=~2u;
   if(machine.buttons&128)v&=~4u;if(machine.buttons&32)v&=~8u;if(machine.buttons&1)v&=~64u;
  }else{v=(v&112)|15;if(machine.buttons&2)v&=~64u;}
  return v;
 }
 fail(&machine.cpu[0],"Unimplemented ColecoVision input port");return 255;
}
static void cv_port_write(void*bus,uint16_t p,uint8_t v){(void)bus;p&=255;
 if((p&0xe0)==0x80){machine.controller=0;return;}
 if((p&0xe0)==0xc0){machine.controller=1;return;}
 if((p&0xe0)==0xa0){
  if(!(p&1)){machine.vram[machine.address]=v;machine.address=(machine.address+1)&16383;machine.read_latch=v;machine.latch=0;return;}
  if(!machine.latch){machine.lo=v;machine.latch=1;return;}machine.latch=0;
  if(v&128){machine.reg[v&7]=machine.lo;if((v&7)==1&&(machine.lo&32))fail(&machine.cpu[0],"ColecoVision VDP NMI requires a reviewed BIOS trampoline");}
  else{machine.address=((v&63)<<8)|machine.lo;if(!(v&64)){machine.read_latch=machine.vram[machine.address];machine.address=(machine.address+1)&16383;}}
  return;
 }
 if((p&0xe0)==0xe0){
  if(v&128)machine.psg_latch=(v>>4)&7;
  unsigned ch=machine.psg_latch/2;
  if(machine.psg_latch&1)machine.volume[ch]=v&15;
  else if(ch<3){if(v&128)machine.tone[ch]=(machine.tone[ch]&1008)|(v&15);else machine.tone[ch]=(machine.tone[ch]&15)|((v&63)<<4);}
  else if(v&7)fail(&machine.cpu[0],"ColecoVision PSG noise unsupported");
  return;
 }
 fail(&machine.cpu[0],"Unimplemented ColecoVision output port");
}
#define PREPARE_SNAPSHOT(s) do{(s).z80.read_port=0;(s).z80.write_port=0;}while(0)
#define RESTORE_BINDINGS() do{machine.z80.read_port=cv_port_read;machine.z80.write_port=cv_port_write;}while(0)
static int render(void){
 static const uint32_t palette[16]={0xff000000,0xff000000,0xff42c821,0xff78dc5e,0xffed5554,0xfffc767d,0xff4d52d4,0xfff5eb42,
  0xff5455fc,0xff7879ff,0xff54c1d4,0xff80cee6,0xff3bb021,0xffba5bc9,0xffcccccc,0xffffffff};
 unsigned mode2=machine.reg[0]&2,text=machine.reg[1]&16,multicolour=machine.reg[1]&8;
 if(multicolour)return fail(&machine.cpu[0],"TMS9918 multicolour mode unsupported");
 unsigned names=(machine.reg[2]&15)*1024,pattern=(machine.reg[4]&7)*2048,colours=machine.reg[3]*64;
 for(unsigned y=0;y<192;y++)for(unsigned x=0;x<256;x++){
  unsigned c=machine.reg[7]&15;
  if(machine.reg[1]&64){
   unsigned sx=text?(x>=8?x-8:256):x,width=text?40:32,cell=text?6:8;
   if(sx<width*cell){unsigned tile=machine.vram[(names+(y/8)*width+sx/cell)&16383];
    unsigned section=mode2?(y&0xc0)*32:0;
    unsigned pat=mode2?((machine.reg[4]&4)*2048)|((section+tile*8+(y&7))&(((machine.reg[4]&3)*2048)|2047)):pattern+tile*8+(y&7);
    unsigned bits=machine.vram[pat&16383],colour=text?machine.reg[7]:machine.vram[(mode2?((machine.reg[3]&128)*64)|((section+tile*8+(y&7))&(((machine.reg[3]&127)*64)|63)):colours+tile/8)&16383];
    c=(bits&(128>>(sx%cell)))?colour>>4:colour&15;if(!c)c=machine.reg[7]&15;
   }
  }pixels[y*256+x]=palette[c];
 }
 if((machine.reg[1]&64)&&!text){
  unsigned table=(machine.reg[5]&127)*128,patterns=(machine.reg[6]&7)*2048,size=machine.reg[1]&2?16:8,zoom=machine.reg[1]&1?2:1;
  for(unsigned y=0;y<192;y++){unsigned sprites=0;uint8_t occupied[256]={0};
   for(unsigned i=0;i<32;i++){unsigned a=(table+i*4)&16383,top=machine.vram[a];if(top==208)break;
    unsigned row=(y-top-1)&255;if(row>=size*zoom)continue;
    if(++sprites>4){machine.status=(machine.status&0xe0)|0x40|i;break;}
    unsigned attr=machine.vram[(a+3)&16383],tile=machine.vram[(a+2)&16383];int left=machine.vram[(a+1)&16383]-(attr&128?32:0);
    if(size==16)tile&=252;
    for(unsigned dx=0;dx<size*zoom;dx++){int x=left+(int)dx;if(x<0||x>=256||!(attr&15))continue;
     unsigned rx=dx/zoom,ry=row/zoom,pat=patterns+tile*8+ry+(rx>=8?16:0);
     if(machine.vram[pat&16383]&(128>>(rx&7))){if(occupied[x])machine.status|=32;else pixels[y*256+x]=palette[attr&15];occupied[x]=1;}
    }
   }
  }
 }return !machine.cpu[0].failed;
}
static unsigned mix_audio(void){
 for(unsigned i=0;i<735;i++){int sample=0;for(unsigned ch=0;ch<3;ch++){
  unsigned t=machine.tone[ch]?machine.tone[ch]:1024,period=32*t*44100;
  machine.phase[ch]=(machine.phase[ch]+3579545)%period;
  sample+=(machine.phase[ch]<period/2?1:-1)*(15-machine.volume[ch])*250;
 }pcm[i]=sample;}return 735;
}
static int frame(Cpu*s){
 machine.status|=128;machine.next_frame+=59659;
 for(unsigned i=0;i<40000&&machine.z80.cycles<machine.next_frame;i++){
  int result=porttool_z80_run(&machine.z80,1,0,cv_read,cv_write);
  if(result!=PORTTOOL_Z80_BUDGET)return fail(s,"Uncompiled ColecoVision instruction, BIOS call or HALT/NMI dependency");
  if(s->failed)return 0;
 }
 return machine.z80.cycles>=machine.next_frame?1:fail(s,"ColecoVision frame budget exhausted");
}
static void initialize(void){screen_w=256;screen_h=192;machine.z80.pc=@ENTRY@;machine.z80.sp=0x73ff;
 for(unsigned i=0;i<4;i++)machine.volume[i]=15;RESTORE_BINDINGS();}
