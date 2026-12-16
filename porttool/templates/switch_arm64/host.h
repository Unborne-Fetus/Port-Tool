#ifndef PORTTOOL_A64_HOST_H
#define PORTTOOL_A64_HOST_H
static int host_init(void);
static uint64_t host_poll(void);
static void host_present(const unsigned char*,unsigned,unsigned);
static void host_audio(const void*,size_t,unsigned,unsigned);
static int host_audio_completed(void);
static void host_audio_wait(void);
static void host_shutdown(void);
static void host_wait(void);
static void host_save_request(int);
static int host_closed,host_audio_available;
static uint64_t host_audio_bytes;
static unsigned host_presented,host_keyboard_events;
static unsigned host_audio_calls,host_audio_checksum;
#endif
