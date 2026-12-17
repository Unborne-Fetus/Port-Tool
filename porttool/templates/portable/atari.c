/* Original fixed-map Atari hardware subset for statically recovered 6502 code.
   Raster timing and sound are approximate. No BIOS or instruction decoder. */
typedef struct {uint16_t pc;uint8_t a,x,y,sp,p;} Mos;
typedef struct {
 Cpu cpu[1];Mos mos;
 uint8_t ram[65536],tia[64],antic[16],gtia[32],maria[32],collision[8],delayed_player[2],delayed_ball,vsync_seen;
 uint32_t video[320*192],buttons,touch_x,touch_y,touch_down,frames;
 unsigned line,hpos,wait,scan,frame_ready,timer,timer_scale,timer_ticks;
 unsigned player[2],missile[2],ball,phase[2];
 unsigned char snapshot_id[64];uint32_t snapshot_checksum;
} Machine;
static Machine machine;
static uint32_t pixels[320*192];
static int16_t pcm[800];
static unsigned screen_w,screen_h;
#define g machine.mos
static const uint32_t atari_colours[128]={@COLOURS@};
static uint32_t colour(unsigned c){return atari_colours[(c>>1)&127];}
static unsigned pad(void){unsigned p=255;
 if(machine.buttons&64)p&=~16u;if(machine.buttons&128)p&=~32u;
 if(machine.buttons&32)p&=~64u;if(machine.buttons&16)p&=~128u;return p;
}
static uint8_t read8(uint16_t a){
#if PLATFORM==13
 a&=8191;if(a&4096)return image_0[a&(sizeof image_0-1)];
 if((a&0x1280)==0x80)return machine.ram[a&127];
 if((a&0x1280)==0x280){
  switch(a&7){case 0:return pad();case 2:return 0xff^((machine.buttons&8)?1:0)^((machine.buttons&4)?2:0);
   case 4:return machine.timer;case 5:return machine.timer_ticks?0:128;default:return 255;}
 }
 if((a&0x1080)==0){if((a&15)==12)return machine.buttons&1?0:128;if((a&15)==13)return 128;
  if((a&15)<8)return machine.collision[a&7];return 128;}
 fail(&machine.cpu[0],"Unimplemented Atari 2600 read");return 255;
#elif PLATFORM==14
 if(a>=0x4000&&a<0xc000)return image_0[a-0x4000];
 if(a<0x4000)return machine.ram[a];
 if(a>=0xc000&&a<0xc020){if(a>=0xc010&&a<=0xc013)return (a==0xc010&&(machine.buttons&1))?0:1;return machine.gtia[a&31];}
 if(a>=0xd400&&a<0xd410){if((a&15)==11)return machine.line/2;return machine.antic[a&15];}
 if(a>=0xe800&&a<0xe810){unsigned k=a&15;if(k==0)return machine.buttons&32?0:machine.buttons&16?228:114;
  if(k==1)return machine.buttons&64?0:machine.buttons&128?228:114;if(k==9)return 0;return 255;}
 fail(&machine.cpu[0],"Unimplemented Atari 5200 read or BIOS dependency");return 255;
#else
 if(a>=CART_BASE)return image_0[a-CART_BASE];
 if(a>=0x1800&&a<0x2800)return machine.ram[a];
 if(a>=0x40&&a<0x100)return machine.ram[0x2000+(a&255)];
 if(a>=0x140&&a<0x200)return machine.ram[0x2100+(a&255)];
 if(a>=0x280&&a<0x300){if((a&3)==0)return pad();return 255;}
 if(a>=0x20&&a<0x40){if(a==0x28)return machine.line<16||machine.line>=208?128:0;return machine.maria[a&31];}
 if(a<0x20)return a==12&&(machine.buttons&1)?0:128;
 fail(&machine.cpu[0],"Unimplemented Atari 7800 read");return 255;
#endif
}
static void write8(uint16_t a,uint8_t v){
#if PLATFORM==13
 a&=8191;if(a&4096){fail(&machine.cpu[0],"Cartridge write or banking unsupported");return;}
 if((a&0x1280)==0x80){machine.ram[a&127]=v;return;}
 if((a&0x1280)==0x280){if((a&0x14)==0x14){unsigned scales[]={1,8,64,1024};machine.timer=v;
  machine.timer_scale=scales[a&3];machine.timer_ticks=(v+1)*machine.timer_scale;return;}return;}
 if((a&0x1080)==0){a&=63;
  if(a==0&&(v&2)&&!(machine.tia[0]&2)){
   if(machine.vsync_seen&&machine.line>100)machine.frame_ready=1;
   machine.vsync_seen=1;machine.line=0;
  }
  if(a==0x1b)machine.delayed_player[1]=machine.tia[0x1c];
  if(a==0x1c){machine.delayed_player[0]=machine.tia[0x1b];machine.delayed_ball=machine.tia[0x1f];}
  machine.tia[a]=v;
  if(a==2)machine.wait=1;
  if(a==3)machine.hpos=0;
  if(a>=0x10&&a<=0x14){unsigned x=machine.hpos*3; x=x<68?3:(x-68+5)%160;
   if(a<0x12)machine.player[a-0x10]=x;else if(a<0x14)machine.missile[a-0x12]=x;else machine.ball=x;}
  if(a==0x2a){for(unsigned i=0;i<5;i++){int motion=machine.tia[0x20+i]>>4;if(motion&8)motion-=16;
   unsigned *p=i<2?&machine.player[i]:i<4?&machine.missile[i-2]:&machine.ball;*p=(*p+160-motion)%160;}}
  if(a==0x2b)for(unsigned i=0x20;i<=0x24;i++)machine.tia[i]=0;
  if(a==0x2c)for(unsigned i=0;i<8;i++)machine.collision[i]=0;
  return;}
 fail(&machine.cpu[0],"Unimplemented Atari 2600 write");
#elif PLATFORM==14
 if(a<0x4000){machine.ram[a]=v;return;}
 if(a>=0xc000&&a<0xc020){machine.gtia[a&31]=v;return;}
 if(a>=0xd400&&a<0xd410){if((a&15)==10)machine.wait=1;
  if((a&15)==14&&v){fail(&machine.cpu[0],"Atari 5200 NMI scheduling unsupported");return;}machine.antic[a&15]=v;return;}
 if(a>=0xe800&&a<0xe810){if((a&15)<4)machine.tia[0x17+(a&1)]=v;return;}
 fail(&machine.cpu[0],"Unimplemented Atari 5200 write or cartridge banking");
#else
 if(a>=0x1800&&a<0x2800){machine.ram[a]=v;return;}
 if(a>=0x40&&a<0x100){machine.ram[0x2000+(a&255)]=v;return;}
 if(a>=0x140&&a<0x200){machine.ram[0x2100+(a&255)]=v;return;}
 if(a>=0x280&&a<0x300)return;
 if(a>=0x20&&a<0x40){machine.maria[a&31]=v;if(a==0x24)machine.wait=1;
  if(a==0x3c&&(v&3)){fail(&machine.cpu[0],"Only MARIA 160A display mode is supported");}return;}
 if(a<0x20){machine.tia[a]=v;return;}
 fail(&machine.cpu[0],"Unimplemented Atari 7800 write or cartridge banking");
#endif
}
static uint8_t mos_nz(uint8_t v){g.p=(g.p&125)|(v&128)|(v?0:2);return v;}
static void compare8(unsigned a,unsigned b){g.p=(g.p&254)|(a>=b);mos_nz(a-b);}
static void adc8(unsigned b,unsigned sub){
 unsigned a=g.a,c=g.p&1,n=sub?(b^255):b,t=a+n+c;uint8_t value=t;
 unsigned overflow=(~(a^n)&(a^value)&128)?64:0;
 mos_nz(value);g.p=(g.p&190)|overflow|(t>255);
 if(g.p&8){
  if(sub){int low=(int)(a&15)-(int)(b&15)-(int)(1-c),high=(int)(a>>4)-(int)(b>>4);
   if(low<0){low-=6;high--;}if(high<0)high-=6;g.a=(uint8_t)(high*16+(low&15));
  }else{unsigned low=(a&15)+(b&15)+c;if(low>9)low+=6;
   unsigned sum=(a&240)+(b&240)+low;
   /* NMOS N and V use the intermediate decimal result before final correction. */
   g.p=(g.p&63)|(sum&128)|((~(a^b)&(a^sum)&128)?64:0);
   if(sum>153)sum+=96;g.p=(g.p&254)|(sum>255);g.a=sum;
  }
 }else g.a=value;
}
static uint8_t shift8(uint8_t v,unsigned kind){unsigned c=g.p&1,carry=(kind&1)?v&1:v>>7;
 unsigned out=kind==0?v*2:kind==1?v/2:kind==2?v*2+c:v/2+c*128;
 g.p=(g.p&254)|carry;return mos_nz(out);
}
static void push8(uint8_t v){write8(256+g.sp--,v);}
static uint8_t pop8(void){return read8(256+(uint8_t)++g.sp);}
static void tia_pixel(unsigned x,unsigned y){
 uint8_t*t=machine.tia;unsigned p=x/4;if(p>=20)p=(t[10]&1)?39-p:p-20;
 unsigned set=p<4?(t[13]>>(4+p))&1:p<12?(t[14]>>(11-p))&1:(t[15]>>(p-12))&1;
 unsigned hit[2]={0},missile[2]={0},ball=(t[39]&1)?machine.delayed_ball:t[31];
 ball=(ball&2)&&((x+160-machine.ball)%160<(1u<<((t[10]>>4)&3)));
 unsigned c=(set||ball)?((set&&(t[10]&2))?t[x<80?6:7]:t[8]):t[9];
 for(int i=1;i>=0;i--){unsigned width=(t[4+i]&7)==5?2:(t[4+i]&7)==7?4:1;
  unsigned shape=(t[37+i]&1)?machine.delayed_player[i]:t[27+i],copies=t[4+i]&7;
  for(unsigned copy=0;copy<3;copy++){unsigned delta=0;
   if(copy==1){if(copies==1||copies==3)delta=16;else if(copies==2||copies==6)delta=32;else if(copies==4)delta=64;else continue;}
   if(copy==2){if(copies==3)delta=32;else if(copies==6)delta=64;else continue;}
   unsigned dx=(x+320-machine.player[i]-delta)%160;
   if(dx<8*width){unsigned b=dx/width;if(!(t[11+i]&8))b=7-b;if((shape>>b)&1)hit[i]=1;}
  }
  unsigned mx=(t[40+i]&2)?(machine.player[i]+4*width)%160:machine.missile[i];
  missile[i]=(t[29+i]&2)&&((x+160-mx)%160<(1u<<((t[4+i]>>4)&3)));
  if(hit[i]||missile[i])c=t[6+i];}
 if((t[10]&4)&&(set||ball))c=t[8];
 machine.collision[0]|=(missile[0]&&hit[1]?128:0)|(missile[0]&&hit[0]?64:0);
 machine.collision[1]|=(missile[1]&&hit[0]?128:0)|(missile[1]&&hit[1]?64:0);
 machine.collision[2]|=(hit[0]&&set?128:0)|(hit[0]&&ball?64:0);
 machine.collision[3]|=(hit[1]&&set?128:0)|(hit[1]&&ball?64:0);
 machine.collision[4]|=(missile[0]&&set?128:0)|(missile[0]&&ball?64:0);
 machine.collision[5]|=(missile[1]&&set?128:0)|(missile[1]&&ball?64:0);
 machine.collision[6]|=ball&&set?128:0;
 machine.collision[7]|=(hit[0]&&hit[1]?128:0)|(missile[0]&&missile[1]?64:0);
 if(t[1]&2)c=0;machine.video[y*screen_w+x]=colour(c);
}
static void tick(unsigned cycles){
 unsigned per_line=PLATFORM==13?76:114;
 if(machine.wait){cycles+=per_line-(machine.hpos+cycles)%per_line;machine.wait=0;}
 while(cycles--){
#if PLATFORM==13
  if(machine.timer_ticks){--machine.timer_ticks;machine.timer=machine.timer_ticks?(machine.timer_ticks-1)/machine.timer_scale:255;}
  else machine.timer=(machine.timer-1)&255;
  if(machine.line>=40&&machine.line<232){for(unsigned i=0;i<3;i++){
   unsigned x=machine.hpos*3+i;if(x>=68&&x<228)tia_pixel(x-68,machine.line-40);}}
#endif
  if(++machine.hpos>=per_line){machine.hpos=0;machine.line++;
   /* A held reset can prevent all guest VSYNC edges. Keep presenting the
      signal while that code runs, using a bounded monitor fallback. */
   if(machine.line>=(PLATFORM==13&&machine.vsync_seen?312u:262u)){machine.line=0;machine.frame_ready=1;}}
 }
}
@BLOCKS@
static int render(void){
#if PLATFORM==13
 bytes_copy(pixels,machine.video,160*192*4);return 1;
#elif PLATFORM==14
 unsigned list=machine.antic[2]+256*machine.antic[3],data=0,y=0;
 for(unsigned commands=0;y<192&&commands<512;commands++){
  unsigned op=read8(list++),mode=op&15;
  if(op&128)return fail(&machine.cpu[0],"ANTIC display list interrupts unsupported");
  if(mode==1){unsigned lo=read8(list++);list=lo+256u*read8(list);if(op&64)break;continue;}
  unsigned height=mode==0?1+((op>>4)&7):1;
  if(op&64){unsigned lo=read8(list++);data=lo+256u*read8(list++);}
  if(mode!=0&&mode!=14&&mode!=15)return fail(&machine.cpu[0],"Only ANTIC blank, E and F bitmap modes are supported");
  for(unsigned row=0;row<height&&y<192;row++,y++)for(unsigned x=0;x<320;x++){
   unsigned c=machine.gtia[26];if(mode==15){unsigned v=read8(data+x/8);if(v&(128>>(x&7)))c=machine.gtia[23];}
   if(mode==14){unsigned v=(read8(data+x/8)>>(6-2*((x/2)&3)))&3;if(v)c=machine.gtia[21+v];}
   pixels[y*320+x]=colour(c);
  }
  if(mode)data+=40;
 }
 for(;y<192;y++)for(unsigned x=0;x<320;x++)pixels[y*320+x]=colour(machine.gtia[26]);
 return !machine.cpu[0].failed;
#else
 for(unsigned i=0;i<320*192;i++)pixels[i]=colour(machine.maria[0]);
 if((machine.maria[28]&96)!=64)return 1;
 unsigned list=machine.maria[16]+256*machine.maria[12],y=0;
 for(unsigned zones=0;y<192&&zones<192;zones++,list+=3){
  unsigned control=read8(list),dl=256u*read8(list+1)+read8(list+2);
  if(control&224)return fail(&machine.cpu[0],"MARIA DLI and holey DMA require additional scheduling");
  for(int offset=control&15;offset>=0&&y<192;offset--,y++){
   unsigned cursor=dl;
   for(unsigned objects=0;objects<64;objects++){
    unsigned flags=read8(cursor+1);if(!(flags&95))break;
    if(!(flags&31))return fail(&machine.cpu[0],"MARIA extended object headers unsupported");
    unsigned address=read8(cursor)+256u*read8(cursor+2)+256*offset;
    unsigned width=32-(flags&31),pal=(flags>>5)*4,x=read8(cursor+3);cursor+=4;
    for(unsigned j=0;j<width;j++){unsigned v=read8(address+j);
     for(unsigned k=0;k<4;k++){unsigned c=(v>>(6-2*k))&3,px=2*(x+4*j+k);if(!c||px>=320)continue;
      pixels[y*320+px]=pixels[y*320+px+1]=colour(machine.maria[pal+c]);}}
   }
  }
 }
 return !machine.cpu[0].failed;
#endif
}
static unsigned mix_audio(void){
 for(unsigned i=0;i<735;i++){int sample=0;for(unsigned ch=0;ch<2;ch++){
  unsigned period=(machine.tia[23+ch]+1)*2;machine.phase[ch]=(machine.phase[ch]+31400)% (44100*period);
  sample+=(machine.phase[ch]<22050*period?1:-1)*(machine.tia[25+ch]&15)*400;
 }pcm[i]=sample;}return 735;
}
static int frame(Cpu*s){machine.frame_ready=0;for(unsigned i=0;i<100000&&!machine.frame_ready;i++)if(!mos_step(s))return 0;
 if(!machine.frame_ready)return fail(s,"6502 frame budget exhausted");return 1;
}
static void initialize(void){screen_w=PLATFORM==13?160:320;screen_h=192;g.pc=@ENTRY@;g.sp=253;g.p=36;machine.timer_scale=1;}
