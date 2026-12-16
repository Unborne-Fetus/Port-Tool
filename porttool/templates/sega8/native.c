#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>

int sega8_init(void);
int sega8_frame(unsigned keys);
const unsigned char *sega8_pixels(void);
const float *sega8_audio(void);
unsigned sega8_width(void),sega8_height(void);

int main(int argc,char **argv){
    int smoke=argc==2&&!strcmp(argv[1],"--smoke");
    SDL_SetMainReady();
    if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_AUDIO))return 1;
    unsigned w=sega8_width(), h=sega8_height();
    SDL_Window *win=SDL_CreateWindow("Port Tool Sega 8-bit",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,w*3,h*3,
                          smoke?SDL_WINDOW_HIDDEN:SDL_WINDOW_RESIZABLE);
    SDL_Renderer *ren=win?SDL_CreateRenderer(win,-1,SDL_RENDERER_SOFTWARE):NULL;
    SDL_Texture *tex=ren?SDL_CreateTexture(ren,SDL_PIXELFORMAT_RGBA32,SDL_TEXTUREACCESS_STREAMING,w,h):NULL;
    SDL_AudioSpec desired={0};desired.freq=48000;desired.format=AUDIO_F32SYS;desired.channels=1;desired.samples=1024;
    SDL_AudioDeviceID audio=SDL_OpenAudioDevice(NULL,0,&desired,NULL,0);
    int code=1,done=0;unsigned frame=0,audible=0;uint32_t first=0,last=0;
    if(!tex||!audio)goto end;
    if(SDL_RenderSetLogicalSize(ren,w,h))goto end;
    SDL_PauseAudioDevice(audio,0);sega8_init();
    Uint64 next=SDL_GetPerformanceCounter(), hz=SDL_GetPerformanceFrequency();
    while(!done&&(!smoke||frame<120)){
        SDL_Event e;
        while(SDL_PollEvent(&e))if(e.type==SDL_QUIT|| (e.type==SDL_KEYDOWN&&e.key.keysym.sym==SDLK_ESCAPE))done=1;
        const Uint8 *k=SDL_GetKeyboardState(NULL);
        unsigned input=(k[SDL_SCANCODE_UP]?1:0)|(k[SDL_SCANCODE_DOWN]?2:0)|(k[SDL_SCANCODE_LEFT]?4:0)
            |(k[SDL_SCANCODE_RIGHT]?8:0)|(k[SDL_SCANCODE_Z]?16:0)|(k[SDL_SCANCODE_X]?32:0)|(k[SDL_SCANCODE_RETURN]?64:0);
        if(smoke)input=frame>=2&&frame<12?8:0;
        int error=sega8_frame(input);
        if(error){fprintf(stderr,"Static CPU/hardware stopped: %d\n",error);goto end;}
        const unsigned char *pixels=sega8_pixels();const float *pcm=sega8_audio();
        if(SDL_UpdateTexture(tex,NULL,pixels,w*4)||SDL_RenderClear(ren)||SDL_RenderCopy(ren,tex,NULL,NULL))goto end;
        SDL_RenderPresent(ren);
        if(SDL_GetQueuedAudioSize(audio)<800*sizeof(float)*8 &&
              SDL_QueueAudio(audio,pcm,800*sizeof(float)))goto end;
        if(smoke){
            uint32_t hash=2166136261u;
            for(unsigned i=0;i<w*h*4;i++)hash=(hash^pixels[i])*16777619u;
            if(frame==1)first=hash;
            if(frame==12)last=hash;
            for(unsigned i=0;i<800;i++)audible+=pcm[i]!=0;
        }else{
            Uint64 now=SDL_GetPerformanceCounter();next+=hz/60;
            if(next>now)SDL_Delay((Uint32)((next-now)*1000/hz));
            else if(now-next>hz/10)next=now;
        }
        frame++;
    }
    if(smoke){
        printf("%ux%u frames=%u before=%08x after=%08x audible=%u\n",w,h,frame,first,last,audible);
        if(frame!=120||first==last||!audible)goto end;
    }
    code=0;
end:
    if(code)fprintf(stderr,"Sega 8-bit player failed: %s\n",SDL_GetError());
    if(audio)SDL_CloseAudioDevice(audio);
    if(tex)SDL_DestroyTexture(tex);
    if(ren)SDL_DestroyRenderer(ren);
    if(win)SDL_DestroyWindow(win);
    SDL_Quit();return code;
}
