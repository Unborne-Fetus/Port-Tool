/* Fixed-cartridge DMG peripherals and arithmetic. The block marker is replaced at
   recovery time with C continuations keyed by statically proven addresses. */
typedef struct {
 uint8_t a,b,c,d,e,h,l,f,halted,stopped,ime,ei,joy,stat;
 uint16_t pc,sp,divider;
 uint32_t lcd,clock,phase[2],length[2];
 uint8_t mem[32768],cart[32768],enabled,bank,mode;
} Dmg;
typedef struct {
 Cpu cpu[1]; Dmg gb;
 uint32_t buttons,touch_x,touch_y,touch_down,frames;
 unsigned char snapshot_id[64];
 uint32_t snapshot_checksum;
} Machine;
static Machine machine;
static unsigned screen_w,screen_h;
static uint32_t pixels[160*144];
static int16_t pcm[800];
#define g machine.gb
#define io(a) g.mem[(a)-0x8000]
enum {Z=128,N=64,H=32,C=16};
#define PAIR(name,hi,lo) static uint16_t name(void){return g.hi*256+g.lo;} \
 static void set_##name(uint16_t v){g.hi=v>>8;g.lo=v;}
PAIR(bc,b,c)
PAIR(de,d,e)
PAIR(hl,h,l)
static void set_af(uint16_t v){g.a=v>>8;g.f=v&240;}
static void joy(void){
 unsigned select=io(0xff00)&48,low=15;
 if(!(select&16))low&=~(machine.buttons>>4);
 if(!(select&32))low&=~machine.buttons;
 if(g.joy&~low&15){io(0xff0f)|=16;g.stopped=0;}
 g.joy=low;io(0xff00)=192|select|low;
}
static int mbc1(void){return image_0[327]>=1&&image_0[327]<=3;}
static int mbc5(void){return image_0[327]>=25;}
static int cart_address(unsigned a){
 if(!image_0[329]||(!g.enabled&&(mbc1()||mbc5())))return -1;
 unsigned mask=image_0[329]==1?2047:8191;
 unsigned bank=(mbc5()||g.mode)&&image_0[329]==3?g.bank&3:0;
 return (int)(8192*bank+(a&mask));
}
static uint8_t get(uint16_t a){
 if(a<0x8000)return image_0[a];
 if(a>=0xa000&&a<0xc000){int i=cart_address(a);return i<0?255:g.cart[i];}
 if(a>=0xe000&&a<0xfe00)a-=8192;
 if(a>=0xfea0&&a<0xff00)return 255;
 if(a==0xff04)return g.divider>>8;
 if(a==0xff4d)return 255;
 if(a==0xff0f)return io(a)|224;
 return io(a);
}
static void put(uint16_t a,uint8_t v){
 if(a<0x8000){
  if(!mbc1()&&!mbc5())return;
  if(a<0x2000)g.enabled=(v&15)==10;
  else if(a<0x4000){
   /* A fixed code map must never run stale code after a bank change. */
   if((mbc5()&&a<0x3000&&!(v&1))||(mbc1()&&(v&31)&&!(v&1)))
    fail(&machine.cpu[0],"ROM remapping requires bank-aware recovery");
  }else if(a<0x6000)g.bank=v&3;
  else if(mbc1())g.mode=v&1;
  return;
 }
 if(a>=0xa000&&a<0xc000){int i=cart_address(a);if(i>=0)g.cart[i]=v;return;}
 if(a>=0xe000&&a<0xfe00)a-=8192;
 if(a>=0xfea0&&a<0xff00)return;
 if(a==0xff04){g.divider=0;return;}
 if(a==0xff41)v=128|(v&120)|(io(a)&7);
 if(a==0xff44)return;
 if(a==0xff40&&!(v&128)){g.lcd=0;io(0xff44)=0;}
 if(a==0xff46){
  if(v>0xdf){fail(&machine.cpu[0],"Invalid OAM DMA page");return;}
  for(unsigned i=0;i<160;i++)io(0xfe00+i)=get(v*256+i);
 }
 if((a==0xff14||a==0xff19)&&(v&128)){
  unsigned ch=a==0xff19;
  g.phase[ch]=0;g.length[ch]=(v&64)?(64-(io(a-3)&63))*44100/256:0xffffffffu;
 }
 if(a==0xff26&&!(v&128))g.length[0]=g.length[1]=0;
 if(a==0xff02&&(v&128)){fail(&machine.cpu[0],"Serial link unsupported");return;}
 io(a)=v;
 if(a==0xff00)joy();
}
static void push(uint16_t v){put(--g.sp,v>>8);put(--g.sp,v);}
static uint16_t pop(void){unsigned lo=get(g.sp++);return lo+256*get(g.sp++);}
static uint8_t inc8(uint8_t a,int sub){
 uint8_t v=a+(sub?-1:1);
 g.f=(g.f&C)|(sub?N:0)|((a&15)==(sub?0:15)?H:0)|(v?0:Z);
 return v;
}
static void addhl(unsigned b){
 unsigned a=hl();
 g.f=(g.f&Z)|(((a&4095)+(b&4095)>4095)?H:0)|(a+b>65535?C:0);
 set_hl(a+b);
}
static uint16_t spadd(unsigned b){
 g.f=((g.sp&15)+(b&15)>15?H:0)|((g.sp&255)+b>255?C:0);
 return g.sp+(b<128?(int)b:(int)b-256);
}
static uint8_t arithmetic(unsigned b,unsigned c,int sub){
 unsigned a=g.a;
 uint8_t v=sub?a-b-c:a+b+c;
 int half=sub?(a&15)<(b&15)+c:(a&15)+(b&15)+c>15;
 int carry=sub?a<b+c:a+b+c>255;
 g.f=(sub?N:0)|(v?0:Z)|(half?H:0)|(carry?C:0);
 return v;
}
static void alu0(unsigned b){g.a=arithmetic(b,0,0);}
static void alu1(unsigned b){g.a=arithmetic(b,!!(g.f&C),0);}
static void alu2(unsigned b){g.a=arithmetic(b,0,1);}
static void alu3(unsigned b){g.a=arithmetic(b,!!(g.f&C),1);}
static void alu4(unsigned b){g.a&=b;g.f=H|(g.a?0:Z);}
static void alu5(unsigned b){g.a^=b;g.f=g.a?0:Z;}
static void alu6(unsigned b){g.a|=b;g.f=g.a?0:Z;}
static void alu7(unsigned b){arithmetic(b,0,1);}
static void daa(void){
 unsigned adjust=0,carry=g.f&C;
 if((g.f&H)||(!(g.f&N)&&(g.a&15)>9))adjust|=6;
 if(carry||(!(g.f&N)&&g.a>153)){adjust|=96;carry=C;}
 g.a=(g.f&N)?g.a-adjust:g.a+adjust;
 g.f=(g.f&N)|carry|(g.a?0:Z);
}
static uint8_t rotate(uint8_t a,unsigned kind){
 unsigned old=!!(g.f&C),carry=(kind&1)?a&1:a>>7;
 uint8_t v=kind==0?a*2+carry:kind==1?a/2+128*carry:
           kind==2?a*2+old:kind==3?a/2+128*old:
           kind==4?a*2:kind==5?a/2+(a&128):kind==6?a*16+a/16:a/2;
 g.f=(carry&&kind!=6?C:0)|(v?0:Z);return v;
}
static void tick(unsigned cost){
 static const unsigned masks[]={512,8,32,128};
 g.clock+=cost;
 for(unsigned n=0;n<cost;n+=4){
  unsigned old=g.divider;g.divider+=4;
  if((io(0xff07)&4)&&(old&~g.divider&masks[io(0xff07)&3])&&!(++io(0xff05))){
   io(0xff05)=io(0xff06);io(0xff0f)|=4;
  }
  if(!(io(0xff40)&128)){g.stat=0;io(0xff41)&=252;continue;}
  g.lcd=(g.lcd+4)%70224;
  unsigned line=g.lcd/456,dot=g.lcd%456;
  if(g.lcd==144*456)io(0xff0f)|=1;
  io(0xff44)=line;
  unsigned mode=line>=144?1:dot<80?2:dot<252?3:0;
  unsigned match=line==io(0xff45);
  io(0xff41)=(io(0xff41)&248)|mode|(match?4:0);
  int high=(match&&(io(0xff41)&64))||(mode!=3&&(io(0xff41)&(8<<mode)));
  if(high&&!g.stat)io(0xff0f)|=2;
  g.stat=high;
 }
}
static void initialize(void){
 screen_w=160;screen_h=144;g.pc=256;g.sp=65534;
 set_af(0x01b0);set_bc(19);set_de(216);set_hl(0x014d);
 io(0xff40)=145;io(0xff41)=128;io(0xff47)=252;io(0xff48)=io(0xff49)=255;
 io(0xff26)=128;io(0xff24)=119;io(0xff25)=243;g.joy=15;joy();
}
@BLOCKS@
static int frame(Cpu*s){
 joy();
 while(g.clock<70224){
  if(s->failed)return 0;
  if(g.stopped)return 1;
  unsigned pending=io(0xff0f)&io(0xffff)&31;
  if(pending){
   g.halted=0;
   if(g.ime){
    unsigned i=0;while(!(pending&(1u<<i)))i++;
    if(!(@IRQ_MASK@u&(1u<<i)))return fail(s,"Unreviewed interrupt vector");
    g.ime=0;io(0xff0f)&=~(1u<<i);push(g.pc);g.pc=64+i*8;tick(20);continue;
   }
  }
  if(g.halted){tick(4);continue;}
  switch(g.pc>>8){
   PAGE_DISPATCH
   default:return fail(s,"Uncompiled SM83 continuation");
  }

 }
 g.clock-=70224;
 return !s->failed;
}
static unsigned tile(unsigned addr,unsigned x,unsigned y){
 unsigned a=addr+2*(y&7),bit=7-(x&7);
 return ((io(a)>>bit)&1)|(((io(a+1)>>bit)&1)<<1);
}
static int render(void){
 unsigned lcd=io(0xff40),height=(lcd&4)?16:8;
 for(int y=0;y<144;y++){
  unsigned sprites[10],count=0;
  for(unsigned a=0xfe00;a<0xfea0&&count<10;a+=4)
   if((unsigned)(y+16-io(a))<height)sprites[count++]=a;
  for(int x=0;x<160;x++){
   unsigned color=0,palette=io(0xff47);
   if((lcd&129)==129){
    int window=(lcd&32)&&y>=io(0xff4a)&&x+7>=io(0xff4b);
    unsigned u=(window?x+7-io(0xff4b):x+io(0xff43))&255;
    unsigned v=(window?y-io(0xff4a):y+io(0xff42))&255;
    unsigned map=(lcd&(window?64:8))?0x9c00:0x9800;
    unsigned id=io(map+(v/8)*32+u/8);
    color=tile(((lcd&16)||id>=128?0x8000:0x9000)+16*id,u,v);
   }else palette=0;
   unsigned best=256,fg=0,attr=0;
   if((lcd&130)==130)for(unsigned i=0;i<count;i++){
    unsigned a=sprites[i],sx=io(a+1),u=x+8-sx;
    if(u>=8||sx>=best)continue;
    unsigned f=io(a+3),v=y+16-io(a);
    if(f&64)v=height-1-v;
    unsigned id=(io(a+2)&(height==16?254:255))+v/8;
    unsigned index=tile(0x8000+16*id,f&32?7-u:u,v);
    if(index){best=sx;fg=index;attr=f;}
   }
   if(fg&&(!(attr&128)||!color)){palette=io((attr&16)?0xff49:0xff48);color=fg;}
   pixels[y*160+x]=0xff000000u|(255-85*((palette>>(color*2))&3))*0x10101u;
  }
 }
 return 1;
}
static unsigned mix_audio(void){
 static const unsigned duty[]={1,2,4,6};
 for(unsigned i=0;i<735;i++){
  int sample=0;
  for(unsigned ch=0;ch<2;ch++){
   unsigned base=0xff11+5*ch;
   if(!g.length[ch]||!(io(0xff26)&128)||!(io(0xff25)&(17<<ch)))continue;
   unsigned freq=io(base+2)+((io(base+3)&7)<<8);
   g.phase[ch]+=(uint32_t)((131072ull<<32)/(44100ull*(2048-freq)));
   sample+=(g.phase[ch]>>29)<duty[io(base)>>6]?600*(io(base+1)>>4):-600*(io(base+1)>>4);
   if(g.length[ch]!=0xffffffffu)g.length[ch]--;
  }
  pcm[i]=sample;
 }
 return 735;
}
#undef PAGE_DISPATCH
#undef g
#undef io
#undef PAIR
