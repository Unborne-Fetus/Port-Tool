#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "apu.h"
#include "cpu.h"
#include "video.h"
#include "render.h"
#include "sound.h"
#include "code.h"

enum { FRAME_SAMPLES=800 };
static uint8_t chr[8192];
static float samples[FRAME_SAMPLES];

static int load_chr(void) {
    char *dir = SDL_GetBasePath();
    if (!dir) return -1;
    size_t n = strlen(dir);
    char *path = SDL_malloc(n + sizeof("cabinet-cart.bin"));
    if (!path) { SDL_free(dir); return -1; }
    memcpy(path, dir, n); memcpy(path+n, "cabinet-cart.bin", sizeof("cabinet-cart.bin"));
    SDL_RWops *f = SDL_RWFromFile(path,"rb");
    SDL_free(path); SDL_free(dir);
    if (!f) return -1;
    int ok=SDL_RWsize(f)==32768+8192 && SDL_RWseek(f,32768,RW_SEEK_SET)==32768 &&
        SDL_RWread(f,chr,1,sizeof(chr))==sizeof(chr);
    SDL_RWclose(f);
    return ok?0:-1;
}

int main(int argc,char **argv) {
    int smoke = argc==2 && strcmp(argv[1],"--smoke")==0;
    SDL_SetMainReady();
    if (SDL_Init(SDL_INIT_VIDEO|SDL_INIT_AUDIO|SDL_INIT_GAMECONTROLLER)!=0) {
        fprintf(stderr,"SDL: %s\n",SDL_GetError()); return 1;
    }
    int result=1;
    SDL_Window *w=NULL;
    SDL_Renderer *render=NULL;
    SDL_Texture *tex=NULL;
    SDL_GameController *pad=NULL;
    SDL_AudioDeviceID audio=0;
    if (load_chr()!=0) { fputs("Missing or invalid local cabinet-cart.bin\n",stderr); goto end; }
    w=SDL_CreateWindow("Port Tool · Mapper 0",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,768,720,
          smoke?SDL_WINDOW_HIDDEN:SDL_WINDOW_RESIZABLE);
    if(!w) goto end;
    render=SDL_CreateRenderer(w,-1,smoke?SDL_RENDERER_SOFTWARE:SDL_RENDERER_ACCELERATED);
    if(!render) render=SDL_CreateRenderer(w,-1,SDL_RENDERER_SOFTWARE);
    if(!render) goto end;
    if(SDL_RenderSetLogicalSize(render,256,240)!=0) goto end;
    tex=SDL_CreateTexture(render,SDL_PIXELFORMAT_RGB24,SDL_TEXTUREACCESS_STREAMING,256,240);
    if(!tex) goto end;
    SDL_AudioSpec desired={0};
    desired.freq=48000;desired.format=AUDIO_F32SYS;desired.channels=1;desired.samples=1024;
    audio=SDL_OpenAudioDevice(NULL,0,&desired,NULL,0);
    if(!audio) goto end;
    SDL_PauseAudioDevice(audio,0);
    cpu_init();video_init(chr);render_init();apu_init(48000);cpu_reset_entry();
    Uint64 then=SDL_GetPerformanceCounter(), freq=SDL_GetPerformanceFrequency();
    unsigned frame_no=0,audio_nz=0;
    uint32_t first_image=0,last_image=0;
    int done=0;
    while(!done && (!smoke || frame_no<350)) {
        SDL_Event e;
        while(SDL_PollEvent(&e)) {
            if(e.type==SDL_QUIT || (e.type==SDL_KEYDOWN && e.key.keysym.sym==SDLK_ESCAPE)) done=1;
        }
        const Uint8 *k=SDL_GetKeyboardState(NULL);
        uint8_t buttons=(k[SDL_SCANCODE_Z]?1:0)|(k[SDL_SCANCODE_X]?2:0)|
            (k[SDL_SCANCODE_LSHIFT]?4:0)|(k[SDL_SCANCODE_RETURN]?8:0)|
            (k[SDL_SCANCODE_UP]?16:0)|(k[SDL_SCANCODE_DOWN]?32:0)|
            (k[SDL_SCANCODE_LEFT]?64:0)|(k[SDL_SCANCODE_RIGHT]?128:0);
        if(pad && !SDL_GameControllerGetAttached(pad)){SDL_GameControllerClose(pad);pad=NULL;}
        if(!pad) for(int i=0;i<SDL_NumJoysticks();i++)if(SDL_IsGameController(i)){pad=SDL_GameControllerOpen(i);if(pad)break;}
        if(pad) {
            const SDL_GameControllerButton b[]={SDL_CONTROLLER_BUTTON_A,SDL_CONTROLLER_BUTTON_X,
                SDL_CONTROLLER_BUTTON_BACK,SDL_CONTROLLER_BUTTON_START,SDL_CONTROLLER_BUTTON_DPAD_UP,
                SDL_CONTROLLER_BUTTON_DPAD_DOWN,SDL_CONTROLLER_BUTTON_DPAD_LEFT,SDL_CONTROLLER_BUTTON_DPAD_RIGHT};
            for(unsigned i=0;i<8;i++)if(SDL_GameControllerGetButton(pad,b[i]))buttons|=(1u<<i);
        }
        if(smoke)buttons=(frame_no==41?8:0)|(frame_no>=217&&frame_no<249?128:0)|(frame_no>=239&&frame_no<249?1:0);
        update_controller1(buttons);next_frame();sound_end_frame();apu_render(samples,FRAME_SAMPLES);
        if(SDL_GetQueuedAudioSize(audio)<sizeof(samples)*8 && SDL_QueueAudio(audio,samples,sizeof(samples))!=0) goto end;
        render_frame();
        if(SDL_UpdateTexture(tex,NULL,frame,256*3)!=0 || SDL_RenderClear(render)!=0 ||
            SDL_RenderCopy(render,tex,NULL,NULL)!=0) goto end;
        SDL_RenderPresent(render);
        if(smoke) {
            uint32_t h=2166136261u;
            for(unsigned i=0;i<sizeof(frame);i++)h=(h^frame[i])*16777619u;
            if(frame_no==41)first_image=h;
            if(frame_no==249)last_image=h;
            if(frame_no>=180)for(unsigned i=0;i<FRAME_SAMPLES;i++)audio_nz+=fabsf(samples[i])>1.e-5f;
        } else {
            Uint64 target=then+(freq/60);
            Uint64 now=SDL_GetPerformanceCounter();
            if(target>now)SDL_Delay((Uint32)((target-now)*1000/freq));
            if(now>target+freq/10)target=now;
            then=target;
        }
        frame_no++;
    }
    if(smoke) {
        printf("SDL rendered %u frames, start image %08x, post-input image %08x, %u non-silent samples\n",
            frame_no,first_image,last_image,audio_nz);
        if(frame_no!=350||!first_image||!last_image||first_image==last_image||audio_nz<100)goto end;
    }
    result=0;
end:
    if(result)fprintf(stderr,"Player failed: %s\n",SDL_GetError());
    if(audio)SDL_CloseAudioDevice(audio);
    if(pad)SDL_GameControllerClose(pad);
    if(tex)SDL_DestroyTexture(tex);
    if(render)SDL_DestroyRenderer(render);
    if(w)SDL_DestroyWindow(w);
    SDL_Quit();return result;
}
