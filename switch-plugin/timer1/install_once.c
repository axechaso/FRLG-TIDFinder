// Local, single-purpose nxlink installer. No socket, process or save access.
#include <switch.h>
#include <stdio.h>
#include <string.h>
#include "local_name.h"

#define BASE "/atmosphere/contents"
#define GAME BASE "/0100554023408000"
#define DIR GAME "/romfs"
#define TARGET DIR "/FireRed_e.gba"
#define STAGE DIR "/" TOKEN ".tmp"
#define SELF "/switch/" TOKEN ".nro"
#define SIZE 0x1000000U
#define BLOCK 0x40000U

extern const unsigned char payload[];
static unsigned char block[BLOCK] __attribute__((aligned(4096)));
static const u8 expected[32] = { EXPECTED_HASH };
static FsFileSystem *sd;

static bool fail(const char *op, Result r) {
    printf("STOP  %s  %08X\n", op, (unsigned)r);
    return false;
}

static bool absent(const char *path) {
    FsDirEntryType type;
    Result r=fsFsGetEntryType(sd,path,&type);
    if (!R_FAILED(r)) return fail("Path already exists. Kept original.",0);
    if (R_VALUE(r)!=0x202) return fail("Check SD path",r);
    return true;
}

static bool directory(const char *path, bool make) {
    FsDirEntryType type;
    Result r=fsFsGetEntryType(sd,path,&type);
    if (make && R_VALUE(r)==0x202) {
        r=fsFsCreateDirectory(sd,path);
        if (R_FAILED(r)) return fail("Create directory",r);
        r=fsFsGetEntryType(sd,path,&type);
    }
    return (R_SUCCEEDED(r) && type==FsDirEntryType_Dir) || fail("Check directory",r);
}

static bool write_stage(void) {
    FsFile file;
    Result r=fsFsOpenFile(sd,STAGE,FsOpenMode_Write,&file);
    if (R_FAILED(r)) return fail("Open staging file",r);
    for (u32 offset=0;offset<SIZE;offset+=BLOCK) {
        r=fsFileWrite(&file,offset,payload+offset,BLOCK,FsWriteOption_None);
        if (R_FAILED(r)) break;
    }
    if (R_SUCCEEDED(r)) r=fsFileFlush(&file);
    fsFileClose(&file);
    return R_SUCCEEDED(r) || fail("Write/flush staging file",r);
}

static bool check_file(const char *path) {
    FsFile file;
    Sha256Context ctx;
    u8 hash[32];
    s64 size=0;
    Result r=fsFsOpenFile(sd,path,FsOpenMode_Read,&file);
    if (R_FAILED(r)) return fail("Read back",r);
    r=fsFileGetSize(&file,&size);
    if (R_FAILED(r) || size!=SIZE) {
        fsFileClose(&file);
        return fail("Unexpected file size",r);
    }
    sha256ContextCreate(&ctx);
    for (u32 offset=0;offset<SIZE;offset+=BLOCK) {
        u64 got=0;
        r=fsFileRead(&file,offset,block,BLOCK,FsReadOption_None,&got);
        if (R_FAILED(r) || got!=BLOCK || memcmp(block,payload+offset,BLOCK)) {
            fsFileClose(&file);
            return fail("Read-back mismatch",r);
        }
        sha256ContextUpdate(&ctx,block,BLOCK);
    }
    fsFileClose(&file);
    sha256ContextGetHash(&ctx,hash);
    return memcmp(expected,hash,32)==0 || fail("SD SHA-256",0);
}

static bool install(void) {
    u8 hash[32];
    sha256CalculateHash(hash,payload,SIZE);
    if (memcmp(expected,hash,32)) return fail("Input SHA-256",0);
    if (!directory(BASE,false)) return false;
    s64 freebytes=0;
    Result r=fsFsGetFreeSpace(sd,BASE,&freebytes);
    if (R_FAILED(r) || freebytes < (s64)SIZE+0x400000) return fail("SD space",r);
    if (!absent(TARGET) || !directory(GAME,true) || !directory(DIR,true) ||
        !absent(TARGET) || !absent(STAGE)) return false;
    r=fsFsCreateFile(sd,STAGE,SIZE,0);
    if (R_FAILED(r)) return fail("Create new staging file",r);
    if (write_stage() && check_file(STAGE) && absent(TARGET)) {
        r=fsFsRenameFile(sd,STAGE,TARGET);
        if (R_SUCCEEDED(r)) return check_file(TARGET);
        fail("Publish new file",r);
    }
    // This path was created exclusively above in the present run.
    r=fsFsDeleteFile(sd,STAGE);
    if (R_FAILED(r)) printf("Staging cleanup failed %08X\n",(unsigned)r);
    return false;
}

int main(int argc,char **argv) {
    consoleInit(NULL);
    printf("FRLG Timer1  |  one-time SD installation\n\n");
    printf("English FireRed   0100554023408000\n");
    printf("Verifying local input and SD file...\n\n");
    consoleUpdate(NULL);
    sd=fsdevGetDeviceFileSystem("sdmc");
    bool ok=sd && install();
    if (!sd) printf("No SD filesystem\n");
    if (ok) {
        printf("VERIFIED  16777216 bytes\n" TARGET "\nSHA256\n");
        for (unsigned i=0;i<32;i++) printf("%02x",expected[i]);
        printf("\n");
    } else printf("STOPPED  Check the message above.\n");
    // Only remove this particular nxlink upload. No generic path arguments.
    if (sd && argc>0 && argv && argv[0] &&
        (!strcmp(argv[0],"sdmc:" SELF) || !strcmp(argv[0],SELF) ||
         !strcmp(argv[0],"sdmc:/" SELF))) {
        Result r=fsFsDeleteFile(sd,SELF);
        printf("Temporary installer cleanup  %08X\n",(unsigned)r);
    } else printf("Temporary file retained  " SELF "\n");
    printf("\nReturning to menu in 35 seconds.\n");
    consoleUpdate(NULL);
    for (int i=0;i<350 && appletMainLoop();i++) svcSleepThread(100000000ULL);
    consoleExit(NULL);
    return 0;
}
