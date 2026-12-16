/* Limited, BIOS-free Sega 8-bit console devices for statically compiled Z80.
 * No opcode reads, CPU interpreter, bank switching or raster-accurate timing.
 * Ports/registers model the selected subset of the Sega 315-5124/5377 and PSG.
 */
#include <stdint.h>
#include "z80-board.h"
#include "cartridge.h"

#define VIDEO_W (SEGA8_GG ? 160 : 256)
#define VIDEO_H (SEGA8_GG ? 144 : 192)
#define CPU_FRAME 59736u
#define AUDIO_COUNT 800
#define PIXELS (VIDEO_W*VIDEO_H)

static PortToolZ80 cpu;
static uint8_t ram[8192],vram[16384],cram[64],reg[16],rgba[PIXELS*4];
static float audio[AUDIO_COUNT];
static uint16_t addr,tone[3],noise_lfsr;
static uint8_t read_latch,lo,code,status,latch,psg_latch,vol[4],noise,stereo,buttons,stop,cramlatch;
static uint32_t phase[4];
static uint64_t next_frame;

static uint8_t rd(void *unused,uint16_t a) {
    (void)unused;
    if(a>=0xc000)return ram[a&8191];
    if(ROM_SIZE==32768)return rom[a&0x7fff];
    return rom[a<ROM_SIZE?a:0];
}

static void wr(void *unused,uint16_t a,uint8_t value) {
    (void)unused;
    if(a>=0xc000){
        ram[a&8191]=value;
        if(a>=0xfffc){
            uint8_t v=(uint8_t)(a==0xfffc?0:a-0xfffd);
            if(value!=v)stop=4; /* no dynamic code/bank substitution */
        }
    }
}

static uint8_t pin(void *unused,uint16_t port) {
    (void)unused;
    switch(port&255){
        case 0x00:if(SEGA8_GG)return buttons&0x40?0x7f:0xff;stop=6;return 0xff;
        case 0xbe: {uint8_t n=read_latch; read_latch=vram[addr++&16383];latch=0;return n;}
        case 0xbf: {uint8_t n=status;status=0;latch=0;return n;}
        case 0xdc:return (uint8_t)~(buttons&0x3f);
        case 0xdd:return 0xff;
        default:stop=6;return 0xff;
    }
}

static void psg(uint8_t value){
    if(value&0x80)psg_latch=(value>>4)&7;
    unsigned ch=psg_latch>>1;
    if(psg_latch&1)vol[ch]=value&15;
    else if(ch==3){noise=value&7;noise_lfsr=0x8000;}
    else if(value&0x80)tone[ch]=(tone[ch]&0x3f0)|(value&15);
    else tone[ch]=(tone[ch]&15)|((value&63)<<4);
}

static void pout(void *unused,uint16_t port,uint8_t value) {
    (void)unused;
    switch(port&255){
        case 0x06:if(SEGA8_GG)stereo=value;else stop=6;break;
        case 0x7e:case 0x7f:psg(value);break;
        case 0xbe:
            if(code==3){
                if(SEGA8_GG){
                    if(!(addr&1))cramlatch=value;
                    else {cram[(addr-1)&63]=cramlatch;cram[addr&63]=value&15;}
                }else cram[addr&31]=value&63;
            } else vram[addr&16383]=value;
            read_latch=value;addr=(addr+1)&16383;latch=0;break;
        case 0xbf:
            if(!latch){lo=value;latch=1;break;}
            addr=((value&63)<<8)|lo;code=value>>6;latch=0;
            if(code==2){
                reg[value&15]=lo;
                if((reg[0]&16)||(reg[1]&64&&(!(reg[0]&4)||(reg[0]&2&&reg[1]&0x18))))stop=7;
            }
            if(!code){read_latch=vram[addr];addr=(addr+1)&16383;}
            break;
        default:stop=6;break;
    }
}

static void colour(uint8_t *p,unsigned ci){
    if(SEGA8_GG){
        p[0]=(cram[ci*2]&15)*17;p[1]=(cram[ci*2]>>4)*17;p[2]=(cram[ci*2+1]&15)*17;
    }else{
        unsigned v=cram[ci];p[0]=(v&3)*85;p[1]=((v>>2)&3)*85;p[2]=(v>>4)*85;
    }
    p[3]=255;
}
static unsigned tile_pixel(unsigned tile,unsigned x,unsigned y){
    const uint8_t *p=vram+tile*32+y*4;unsigned mask=128u>>x;
    return ((p[0]&mask)?1:0)|((p[1]&mask)?2:0)|((p[2]&mask)?4:0)|((p[3]&mask)?8:0);
}
static void draw(void){
    unsigned table=(reg[2]&14)<<10, fg=(reg[5]&126)<<7, backdrop=16+(reg[7]&15);
    for(unsigned y=0;y<VIDEO_H;++y){
        unsigned sy=y+(SEGA8_GG?24:0);
        uint8_t sprite[256]={0};unsigned count=0;
        if((reg[0]&4)&&(reg[1]&64)){
            unsigned zoom=(reg[1]&1)?2:1,h=(reg[1]&2)?16:8;
            for(unsigned i=0;i<64;i++){
                unsigned top=vram[fg+i];if(top==208)break;
                unsigned row=(sy-top-1)&255;if(row>=h*zoom)continue;
                if(++count>8){status|=0x40;break;}
                int left=vram[fg+128+2*i]-((reg[0]&8)?8:0);
                unsigned tile=vram[fg+129+2*i]+((reg[6]&4)?256:0);
                if(h==16)tile&=~1u;
                for(unsigned j=0;j<8*zoom;j++){
                    int x=left+(int)j;if(x<0||x>=256)continue;
                    unsigned pix=tile_pixel(tile+row/(zoom*8),j/zoom,(row/zoom)%8);
                    if(!pix)continue;
                    if(sprite[x])status|=0x20;else sprite[x]=(uint8_t)(16+pix);
                }
            }
        }
        for(unsigned x=0;x<VIDEO_W;++x){
            unsigned sx=x+(SEGA8_GG?48:0), ci=backdrop;
            if((reg[0]&4)&&(reg[1]&64) && (!(reg[0]&32)||sx>=8)){
                unsigned hx=(sx-((sy<16&&(reg[0]&64))?0:reg[8]))&255;
                unsigned vy=(sy+((sx>=192&&(reg[0]&128))?0:reg[9]))%224;
                unsigned a=(table+(vy/8)*64+(hx/8)*2)&16383;
                unsigned attr=vram[a+1], tile=vram[a]|((attr&1)<<8);
                unsigned c=tile_pixel(tile,(attr&2)?7-(hx&7):(hx&7),(attr&4)?7-(vy&7):(vy&7));
                ci=(attr&8?16:0)+c;
                if(sprite[sx] && (!(attr&16)||!c))ci=sprite[sx];
            }
            colour(rgba+(y*VIDEO_W+x)*4,ci);
        }
    }
}
static void sound(void){
    static const float atten[]={0.18f,0.143f,0.113f,0.090f,0.072f,0.057f,0.045f,0.036f,
                                0.029f,0.023f,0.018f,0.014f,0.011f,0.009f,0.007f,0};
    for(unsigned i=0;i<AUDIO_COUNT;i++){
        float sum=0;
        for(unsigned ch=0;ch<4;ch++){
            unsigned divisor=ch<3?tone[ch]:(noise&3)==3?tone[2]:(16u<<(noise&3));
            if(!divisor)divisor=1024;
            uint32_t step=(uint32_t)((UINT64_C(10009133274)+divisor/2)/divisor);
            uint32_t old=phase[ch];phase[ch]+=step;
            if(ch==3&&phase[ch]<old){
                unsigned bit=(noise&4)?((noise_lfsr^(noise_lfsr>>3))&1):(noise_lfsr&1);
                noise_lfsr=(noise_lfsr>>1)|(bit<<15);
            }
            if(!SEGA8_GG||(stereo&(17u<<ch)))sum+=(ch<3?phase[ch]>>31:noise_lfsr&1)?atten[vol[ch]]:-atten[vol[ch]];
        }
        audio[i]=sum;
    }
}
int sega8_init(void){
    cpu.read_port=pin;cpu.write_port=pout;
    for(unsigned i=0;i<4;i++)vol[i]=15;
    stereo=255;noise_lfsr=0x8000;next_frame=CPU_FRAME;return 0;
}
int sega8_frame(unsigned keys){
    if(stop)return stop;
    buttons=(uint8_t)keys;status|=0x80;
    if((reg[1]&32)&&porttool_board_main_interrupt(&cpu,0,0,wr)<0)return stop=5;
    while(cpu.cycles<next_frame){
        int x=porttool_board_main_run(&cpu,64,0,rd,wr);
        if(x==PORTTOOL_Z80_HALT_NEEDS_INTERRUPT){
            unsigned m=cpu.cycles<next_frame?(unsigned)((next_frame-cpu.cycles+3)/4):0;
            porttool_z80_m1(&cpu,m);cpu.cycles+=m*4;break;
        }
        if(x!=PORTTOOL_Z80_BUDGET)return stop=1;
        if(stop)return stop;
    }
    next_frame+=CPU_FRAME;
    draw();sound();return 0;
}
const unsigned char *sega8_pixels(void){return rgba;}
const float *sega8_audio(void){return audio;}
unsigned sega8_width(void){return VIDEO_W;}
unsigned sega8_height(void){return VIDEO_H;}
