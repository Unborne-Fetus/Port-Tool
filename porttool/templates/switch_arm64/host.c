/* Platform presentation only. The game rules remain generated ARM64 C. */
#if defined(_WIN32) && !defined(A64_HEADLESS)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>
static HWND host_window;
static unsigned char *host_dib;
static unsigned host_w,host_h;
static HWAVEOUT host_wave;
static WAVEHDR host_audio_headers[8];
static unsigned char *host_audio_data[8];
static unsigned host_audio_slot;
static uint64_t host_keys;
static uint64_t host_button(WPARAM key) {
    switch(key){case VK_LEFT:case 'A':return 1ull<<12;case VK_UP:case 'W':return 1ull<<13;
    case VK_RIGHT:case 'D':return 1ull<<14;case VK_DOWN:case 'S':return 1ull<<15;
    case 'Z':return 1;case 'X':return 2;case 'C':return 4;case 'V':return 8;
    case VK_RETURN:return 1ull<<10;case VK_SPACE:return 1ull<<11;default:return 0;}
}
static void host_paint(HDC dc) {
    if(!host_dib)return;
    BITMAPINFO info;memset(&info,0,sizeof info);info.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth=host_w;info.bmiHeader.biHeight=-(LONG)host_h;info.bmiHeader.biPlanes=1;info.bmiHeader.biBitCount=32;info.bmiHeader.biCompression=BI_RGB;
    RECT rect;GetClientRect(host_window,&rect);SetStretchBltMode(dc,COLORONCOLOR);
    int rows=StretchDIBits(dc,0,0,rect.right,rect.bottom,0,0,host_w,host_h,host_dib,&info,DIB_RGB_COLORS,SRCCOPY);
    if(rows&&rows!=GDI_ERROR)host_presented++;
}
static LRESULT CALLBACK host_proc(HWND window,UINT message,WPARAM wp,LPARAM lp) {
    if(message==WM_CLOSE){host_closed=1;DestroyWindow(window);return 0;}
    if(message==WM_DESTROY){host_closed=1;return 0;}
    if(message==WM_KILLFOCUS){host_keys=0;return 0;}
    if(message==WM_KEYDOWN){host_keyboard_events++;host_keys|=host_button(wp);if(!(lp&(1L<<30))){if(wp==VK_F5)host_save_request(1);if(wp==VK_F9)host_save_request(2);}return 0;}
    if(message==WM_KEYUP){host_keyboard_events++;host_keys&=~host_button(wp);return 0;}
    if(message==WM_PAINT){PAINTSTRUCT p;HDC dc=BeginPaint(window,&p);host_paint(dc);EndPaint(window,&p);return 0;}
    return DefWindowProc(window,message,wp,lp);
}
static int host_init(void) {
    WNDCLASSA cls;memset(&cls,0,sizeof cls);cls.lpfnWndProc=host_proc;cls.hInstance=GetModuleHandle(NULL);cls.lpszClassName="PortToolARM64";cls.hCursor=LoadCursor(NULL,IDC_ARROW);
    if(!RegisterClassA(&cls)&&GetLastError()!=ERROR_CLASS_ALREADY_EXISTS)return 0;
    host_window=CreateWindowA(cls.lpszClassName,"Port Tool - recovered Switch homebrew",WS_OVERLAPPEDWINDOW|WS_VISIBLE,CW_USEDEFAULT,CW_USEDEFAULT,960,580,NULL,NULL,cls.hInstance,NULL);
    return host_window!=NULL;
}
static uint64_t host_poll(void){MSG m;while(PeekMessage(&m,NULL,0,0,PM_REMOVE)){TranslateMessage(&m);DispatchMessage(&m);}return host_keys;}
static void host_present(const unsigned char *pixels,unsigned width,unsigned height) {
    if(host_w!=width||host_h!=height){free(host_dib);host_dib=malloc((size_t)width*height*4);host_w=width;host_h=height;}
    if(!host_dib)return;
    for(size_t i=0;i<(size_t)width*height;i++){host_dib[4*i]=pixels[4*i+2];host_dib[4*i+1]=pixels[4*i+1];host_dib[4*i+2]=pixels[4*i];host_dib[4*i+3]=255;}
    HDC dc=GetDC(host_window);host_paint(dc);ReleaseDC(host_window,dc);
}
static void host_audio(const void *data,size_t bytes,unsigned rate,unsigned channels) {
    host_audio_calls++;host_audio_checksum=fingerprint(data,bytes);
    if(!host_wave){WAVEFORMATEX f;memset(&f,0,sizeof f);f.wFormatTag=WAVE_FORMAT_PCM;f.nChannels=channels;f.nSamplesPerSec=rate;f.wBitsPerSample=16;f.nBlockAlign=channels*2;f.nAvgBytesPerSec=rate*f.nBlockAlign;
        if(waveOutOpen(&host_wave,WAVE_MAPPER,&f,0,0,CALLBACK_NULL)!=MMSYSERR_NOERROR)return;host_audio_available=1;}
    unsigned slot=host_audio_slot++%8;WAVEHDR *h=&host_audio_headers[slot];
    if(h->dwFlags&WHDR_PREPARED){if(!(h->dwFlags&WHDR_DONE)){a64_fail(&machine,"host audio queue overflow");return;}waveOutUnprepareHeader(host_wave,h,sizeof *h);free(host_audio_data[slot]);}
    memset(h,0,sizeof *h);host_audio_data[slot]=malloc(bytes);if(!host_audio_data[slot])return;
    memcpy(host_audio_data[slot],data,bytes);h->lpData=(LPSTR)host_audio_data[slot];h->dwBufferLength=(DWORD)bytes;
    if(waveOutPrepareHeader(host_wave,h,sizeof *h)!=MMSYSERR_NOERROR||waveOutWrite(host_wave,h,sizeof *h)!=MMSYSERR_NOERROR){a64_fail(&machine,"host audio device rejected PCM");return;}host_audio_bytes+=bytes;
}
static int host_audio_completed(void){if(!host_wave)return 1;for(unsigned i=0;i<8;i++)if((host_audio_headers[i].dwFlags&WHDR_PREPARED)&&!(host_audio_headers[i].dwFlags&WHDR_DONE))return 0;return 1;}
static void host_audio_wait(void){while(!host_audio_completed()&&!host_closed){host_poll();Sleep(1);}}
static void host_wait(void){Sleep(16);}
static void host_shutdown(void){if(host_wave){waveOutReset(host_wave);for(unsigned i=0;i<8;i++){if(host_audio_headers[i].dwFlags&WHDR_PREPARED)waveOutUnprepareHeader(host_wave,&host_audio_headers[i],sizeof(WAVEHDR));free(host_audio_data[i]);}waveOutClose(host_wave);}free(host_dib);if(host_window)DestroyWindow(host_window);}
#elif defined(__EMSCRIPTEN__)
#include <emscripten.h>
static uint64_t host_web_buttons;
static int host_init(void){return 1;}
static uint64_t host_poll(void){return host_web_buttons;}
static void host_present(const unsigned char*p,unsigned w,unsigned h){(void)p;(void)w;(void)h;}
EM_JS(int,host_web_audio,(const void *p,size_t n,unsigned rate,unsigned channels),{
    var ctx=Module.portToolAudio;if(!ctx||ctx.state!=='running'){return 0;}var samples=HEAP16.subarray(p>>1,(p+n)>>1);var b=ctx.createBuffer(channels,samples.length/channels,rate);
    for(var c=0;c<channels;c++){var out=b.getChannelData(c);for(var i=0;i<out.length;i++)out[i]=samples[i*channels+c]/32768;}
    var source=ctx.createBufferSource();source.buffer=b;source.connect(ctx.destination);var when=Math.max(ctx.currentTime,Module.portToolAudioEnd||0);source.start(when);Module.portToolAudioEnd=when+b.duration;return 1;
});
static void host_audio(const void*p,size_t n,unsigned rate,unsigned channels){host_audio_calls++;host_audio_checksum=fingerprint(p,n);if(host_web_audio(p,n,rate,channels)){host_audio_bytes+=n;host_audio_available=1;}}
EM_JS(int,host_web_audio_completed,(),{var ctx=Module.portToolAudio;return !ctx||ctx.state!=='running'||ctx.currentTime>=(Module.portToolAudioEnd||0);});
static int host_audio_completed(void){return host_web_audio_completed();}
static void host_audio_wait(void){}
static void host_wait(void){}
static void host_shutdown(void){}
#else
static int host_init(void){return 1;}
static uint64_t host_poll(void){return 0;}
static void host_present(const unsigned char*p,unsigned w,unsigned h){(void)p;(void)w;(void)h;}
static void host_audio(const void*p,size_t n,unsigned rate,unsigned channels){(void)rate;(void)channels;host_audio_calls++;host_audio_checksum=fingerprint(p,n);host_audio_bytes+=n;}
static int host_audio_completed(void){return 1;}
static void host_audio_wait(void){}
static void host_wait(void){}
static void host_shutdown(void){}
#endif
