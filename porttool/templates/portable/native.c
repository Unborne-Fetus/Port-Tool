/* Portable local presentation. Game rules are statically generated in game.c. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "game.c"
#if defined(_WIN32) && !defined(PORTTOOL_HEADLESS) && !defined(PORTTOOL_LIBRARY)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>
static HWND window;
static unsigned buttons,closed,keyboard_events,presented,touch_x,touch_y,touch_down;
static unsigned char dib[512*384*4];
static HWAVEOUT wave;
static WAVEHDR headers[8];
static int16_t audio_buffers[8][800];
static unsigned audio_slot,audio_queued,audio_available,file_saves,file_loads;
static const char *state_path="game.ptstate";
static int save_file(void){FILE*f=fopen(state_path,"wb");if(!f)return 0;unsigned n=pt_state_size();int ok=fwrite(pt_save(),1,n,f)==n;return fclose(f)==0&&ok;}
static int load_file(void){FILE*f=fopen(state_path,"rb");if(!f)return 0;unsigned n=pt_state_size();void*p=pt_save();int ok=fread(p,1,n,f)==n&&fgetc(f)==EOF;fclose(f);return ok&&pt_load(n);}
static unsigned key(WPARAM k){switch(k){case 'Z':return 1;case 'X':return 2;case VK_SPACE:return 4;case VK_RETURN:return 8;
 case VK_RIGHT:case 'D':return 16;case VK_LEFT:case 'A':return 32;case VK_UP:case 'W':return 64;case VK_DOWN:case 'S':return 128;
 case 'E':return 256;case 'Q':return 512;default:return 0;}}
static void paint(HDC dc){
 unsigned w=pt_width(),h=pt_height();if(!w||!h)return;const unsigned char*p=(const unsigned char*)pt_pixels();
 for(unsigned i=0;i<w*h;i++){dib[i*4]=p[i*4+2];dib[i*4+1]=p[i*4+1];dib[i*4+2]=p[i*4];dib[i*4+3]=255;}
 BITMAPINFO info;memset(&info,0,sizeof info);info.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);info.bmiHeader.biWidth=w;info.bmiHeader.biHeight=-(LONG)h;info.bmiHeader.biPlanes=1;info.bmiHeader.biBitCount=32;info.bmiHeader.biCompression=BI_RGB;
 RECT r;GetClientRect(window,&r);SetStretchBltMode(dc,COLORONCOLOR);
 int rows=StretchDIBits(dc,0,0,r.right,r.bottom,0,0,w,h,dib,&info,DIB_RGB_COLORS,SRCCOPY);if(rows&&rows!=GDI_ERROR)presented++;
}
static void pointer(LPARAM lp){RECT r;GetClientRect(window,&r);int x=(short)LOWORD(lp),y=(short)HIWORD(lp);touch_x=r.right?(unsigned)(x<0?0:x)*256u/(unsigned)r.right:0;int yy=r.bottom?y*(int)pt_height()/r.bottom-192:0;touch_y=yy<0?0:yy>191?191:(unsigned)yy;touch_down=y>=r.bottom/2;}
static LRESULT CALLBACK window_proc(HWND wnd,UINT msg,WPARAM wp,LPARAM lp){
 if(msg==WM_DESTROY){closed=1;return 0;}
 if(msg==WM_CLOSE){DestroyWindow(wnd);return 0;}
 if(msg==WM_KILLFOCUS){buttons=touch_down=0;return 0;}
 if(msg==WM_KEYDOWN){keyboard_events++;buttons|=key(wp);if(!(lp&(1L<<30))){if(wp==VK_F5)file_saves+=save_file();if(wp==VK_F9)file_loads+=load_file();}return 0;}
 if(msg==WM_KEYUP){keyboard_events++;buttons&=~key(wp);return 0;}
 if(msg==WM_LBUTTONDOWN){SetCapture(wnd);pointer(lp);return 0;}
 if(msg==WM_MOUSEMOVE&&(wp&MK_LBUTTON)){pointer(lp);return 0;}
 if(msg==WM_LBUTTONUP||msg==WM_CAPTURECHANGED){touch_down=0;if(msg==WM_LBUTTONUP)ReleaseCapture();return 0;}
 if(msg==WM_PAINT){PAINTSTRUCT ps;HDC dc=BeginPaint(wnd,&ps);paint(dc);EndPaint(wnd,&ps);return 0;}
 return DefWindowProc(wnd,msg,wp,lp);
}
static int open_window(void){WNDCLASSA cls;memset(&cls,0,sizeof cls);cls.lpfnWndProc=window_proc;cls.hInstance=GetModuleHandle(NULL);cls.lpszClassName="PortToolHomebrew";cls.hCursor=LoadCursor(NULL,IDC_ARROW);
 if(!RegisterClassA(&cls)&&GetLastError()!=ERROR_CLASS_ALREADY_EXISTS)return 0;
 window=CreateWindowA(cls.lpszClassName,"Port Tool - local static homebrew",WS_OVERLAPPEDWINDOW|WS_VISIBLE,CW_USEDEFAULT,CW_USEDEFAULT,640,640,NULL,NULL,cls.hInstance,NULL);return window!=NULL;}
static void audio(void){unsigned count=pt_audio_count();if(!count)return;
 if(!wave){WAVEFORMATEX f;memset(&f,0,sizeof f);f.wFormatTag=WAVE_FORMAT_PCM;f.nChannels=1;f.nSamplesPerSec=44100;f.wBitsPerSample=16;f.nBlockAlign=2;f.nAvgBytesPerSec=88200;
  if(waveOutOpen(&wave,WAVE_MAPPER,&f,0,0,CALLBACK_NULL)!=MMSYSERR_NOERROR)return;audio_available=1;}
 unsigned slot=audio_slot++%8;WAVEHDR*h=&headers[slot];if(h->dwFlags&WHDR_PREPARED){if(!(h->dwFlags&WHDR_DONE))return;waveOutUnprepareHeader(wave,h,sizeof *h);}
 memcpy(audio_buffers[slot],pt_pcm(),count*2);memset(h,0,sizeof *h);h->lpData=(LPSTR)audio_buffers[slot];h->dwBufferLength=count*2;
 if(waveOutPrepareHeader(wave,h,sizeof *h)==MMSYSERR_NOERROR&&waveOutWrite(wave,h,sizeof *h)==MMSYSERR_NOERROR)audio_queued++;
}
static void shutdown(void){if(wave){waveOutReset(wave);for(unsigned i=0;i<8;i++)if(headers[i].dwFlags&WHDR_PREPARED)waveOutUnprepareHeader(wave,&headers[i],sizeof headers[i]);waveOutClose(wave);}if(window&&!closed)DestroyWindow(window);}
#endif
#ifndef PORTTOOL_LIBRARY
int main(int argc,char**argv){
 unsigned limit=0,script_buttons=0,fast=0,save_at=~0u,load_at=~0u;const char*trace_path=NULL;FILE*trace=NULL;
 for(int i=1;i<argc;i++){
  if(!strcmp(argv[i],"--frames")&&i+1<argc)limit=(unsigned)strtoul(argv[++i],NULL,0);
  else if(!strcmp(argv[i],"--buttons")&&i+1<argc)script_buttons=(unsigned)strtoul(argv[++i],NULL,0);
  else if(!strcmp(argv[i],"--trace")&&i+1<argc)trace_path=argv[++i];
  else if(!strcmp(argv[i],"--save-at")&&i+1<argc)save_at=(unsigned)strtoul(argv[++i],NULL,0);
  else if(!strcmp(argv[i],"--load-at")&&i+1<argc)load_at=(unsigned)strtoul(argv[++i],NULL,0);
  else if(!strcmp(argv[i],"--fast"))fast=1;
#if defined(_WIN32) && !defined(PORTTOOL_HEADLESS)
  else if(!strcmp(argv[i],"--state")&&i+1<argc)state_path=argv[++i];
#endif
  else {fprintf(stderr,"Unknown/incomplete argument: %s\n",argv[i]);return 2;}
 }
 if(trace_path){trace=fopen(trace_path,"w");if(!trace)return 2;}
 if(!pt_init())return 1;
#if defined(_WIN32) && !defined(PORTTOOL_HEADLESS)
 if(!open_window())return 1;
#else
 if(!limit)limit=120;
#endif
 unsigned frame=0,ok=1,saves=0,loads=0;void*snapshot=NULL;
 while(!limit||frame<limit){unsigned input=script_buttons,x=0,y=0,down=0;
#if defined(_WIN32) && !defined(PORTTOOL_HEADLESS)
  MSG message;while(PeekMessage(&message,NULL,0,0,PM_REMOVE)){TranslateMessage(&message);DispatchMessage(&message);}if(closed)break;input|=buttons;x=touch_x;y=touch_y;down=touch_down;
#endif
  if(frame==load_at&&snapshot){bytes_copy(pt_save(),snapshot,pt_state_size());loads+=pt_load(pt_state_size());}
  if(!pt_step(input,x,y,down)){ok=0;break;}
  if(frame==save_at){snapshot=malloc(pt_state_size());if(!snapshot){ok=0;break;}bytes_copy(snapshot,pt_save(),pt_state_size());saves++;}
#if defined(_WIN32) && !defined(PORTTOOL_HEADLESS)
  HDC dc=GetDC(window);paint(dc);ReleaseDC(window,dc);audio();if(!fast)Sleep(16);
#else
  (void)fast;
#endif
  if(trace){fprintf(trace,"{\"frame\":%u,\"buttons\":%u,\"hash\":%u,\"audio_samples\":%u,\"audio_hash\":%u,\"touch_down\":%u,\"touch_x\":%u,\"touch_y\":%u,\"touch_pixel\":%u}\n",frame,input,pt_hash(),pt_audio_count(),fingerprint(pt_pcm(),pt_audio_count()*2),machine.touch_down,machine.touch_x,machine.touch_y,PLATFORM==1?pixels[(192+machine.touch_y)*256+machine.touch_x]&0xffffffu:0);fflush(trace);}
  frame++;
 }
 free(snapshot);if(trace)fclose(trace);
 if(!ok)fprintf(stderr,"%s\n",pt_error());
 printf("{\"ok\":%s,\"frames\":%u,\"hash\":%u,\"saves\":%u,\"loads\":%u",ok?"true":"false",frame,pt_hash(),saves,loads);
#if defined(_WIN32) && !defined(PORTTOOL_HEADLESS)
 printf(",\"presented\":%u,\"keyboard_events\":%u,\"audio_available\":%s,\"audio_queued\":%u,\"file_saves\":%u,\"file_loads\":%u",presented,keyboard_events,audio_available?"true":"false",audio_queued,file_saves,file_loads);shutdown();
#endif
 printf("}\n");return ok?0:1;
}
#endif
