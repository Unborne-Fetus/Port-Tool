#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif
static Machine saved_machine;
static unsigned audio_count;
#ifndef PREPARE_SNAPSHOT
#define PREPARE_SNAPSHOT(s) ((void)0)
#endif
#ifndef RESTORE_BINDINGS
#define RESTORE_BINDINGS() ((void)0)
#endif
API unsigned pt_width(void){return screen_w;}
API unsigned pt_height(void){return screen_h;}
API const uint32_t *pt_pixels(void){return pixels;}
API const int16_t *pt_pcm(void){return pcm;}
API unsigned pt_audio_count(void){return audio_count;}
API const char *pt_error(void){return last_error?last_error:"";}
API unsigned pt_hash(void){return fingerprint(pixels,(size_t)screen_w*screen_h*4);}
API unsigned pt_state_size(void){return sizeof(Machine);}
API void *pt_save(void){bytes_copy(&saved_machine,&machine,sizeof machine);PREPARE_SNAPSHOT(saved_machine);saved_machine.snapshot_checksum=0;saved_machine.snapshot_checksum=fingerprint(&saved_machine,sizeof saved_machine);return &saved_machine;}
API int pt_load(unsigned size){
 if(size!=sizeof machine||!bytes_equal(saved_machine.snapshot_id,"@BUILD_ID@",64))return 0;
 unsigned checksum=saved_machine.snapshot_checksum;saved_machine.snapshot_checksum=0;unsigned actual=fingerprint(&saved_machine,sizeof saved_machine);saved_machine.snapshot_checksum=checksum;if(checksum!=actual)return 0;
#if PLATFORM==16
 if(saved_machine.address>16383||saved_machine.latch>1||saved_machine.controller>1)return 0;
#elif PLATFORM>=13 && PLATFORM<=15
 if(saved_machine.line>=(PLATFORM==13?524u:262u)||saved_machine.hpos>=(PLATFORM==13?76u:114u)||saved_machine.wait>1||saved_machine.frame_ready>1||!saved_machine.timer_scale)return 0;
#elif PLATFORM==12
 if(saved_machine.gb.clock>=24||saved_machine.gb.lcd>=70224||saved_machine.gb.ei>2)return 0;
#else
 if(saved_machine.gpu_phase>2||saved_machine.pad_phase>5||saved_machine.touch_x>255||saved_machine.touch_y>191||saved_machine.ng_address>65535)return 0;
 if(saved_machine.gs_phase>1||saved_machine.firmware_audio_length>800||saved_machine.firmware_audio_pending>800||saved_machine.pce_vdc_select>=20||saved_machine.pce_vram_address>32767||saved_machine.pce_palette_address>511||saved_machine.pce_freq>4095)return 0;
 if(PLATFORM==10&&(saved_machine.display_address>VRAM_SIZE-512*272*4||saved_machine.display_stride!=512||saved_machine.display_format!=3))return 0;
#endif
 for(unsigned i=0;i<IMAGE_COUNT;i++)if(saved_machine.cpu[i].failed)return 0;
 bytes_copy(&machine,&saved_machine,sizeof machine);RESTORE_BINDINGS();machine.snapshot_checksum=0;machine.buttons=machine.touch_down=0;last_error=0;
 audio_count=0;return render();
}
API int pt_init(void){
 bytes_zero(&machine,sizeof machine);last_error=0;audio_count=0;screen_w=screen_h=0;
#if PLATFORM<12
 for(unsigned i=0;i<4;i++)machine.psg_volume[i]=15;
#endif
 bytes_copy(machine.snapshot_id,"@BUILD_ID@",64);@INIT@
 return 1;
}
API int pt_step(unsigned buttons,unsigned x,unsigned y,unsigned touch){
 machine.buttons=buttons&1023;machine.touch_x=x<256?x:255;machine.touch_y=y<192?y:191;machine.touch_down=!!touch;
 @STEP@
 machine.frames++;if(!render())return 0;audio_count=mix_audio();
 return !machine.cpu[0].failed;
}
/* Optimizing freestanding compilers may introduce these calls for aggregates. */
#if defined(__wasm__)
void *memcpy(void*d,const void*s,size_t n){bytes_copy(d,s,n);return d;}
void *memset(void*d,int v,size_t n){unsigned char*p=d;while(n--)*p++=(unsigned char)v;return d;}
#endif
