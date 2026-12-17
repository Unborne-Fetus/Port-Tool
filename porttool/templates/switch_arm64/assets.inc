/* Empty mount for locally recovered inputs without a RomFS image. */
typedef struct {const char*name;size_t offset,size;} A64RomFile;
#define A64_ROMFS_PRESENT 0
#define A64_ROMFS_FILES 0u
static const unsigned char a64_romfs_blob[1]={0};
static const A64RomFile a64_romfs_files[1]={{0,0,0}};
