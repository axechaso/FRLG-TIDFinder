// One paired installation / restoration for the local timing experiment.
// Only the fixed English overlay and our unique scratch files are accessible.
#include <switch.h>
#include <stdio.h>
#include <string.h>
#include "local_name.h"

#define TARGET "/atmosphere/contents/0100554023408000/romfs/FireRed_e.gba"
#define TMP "/switch/" TOKEN ".tmp"
#define BACKUP "/switch/" TOKEN ".bak"
#define SELF "/switch/" TOKEN ".nro"
#define SIZE 0x1000000U
#define BLOCK 0x40000U
static const u8 before[32]={BASE_HASH}, after[32]={AUDIO_HASH};
static u8 buf[BLOCK] __attribute__((aligned(4096)));
static FsFileSystem* sd;

static bool error(const char* step, Result rc) {
    printf("STOP  %s  %08X\n",step,(unsigned)rc);
    return false;
}
static int exists(const char* path) {
    FsDirEntryType type;
    Result r=fsFsGetEntryType(sd,path,&type);
    if (R_VALUE(r)==0x202) return 0;
    if (R_SUCCEEDED(r) && type==FsDirEntryType_File) return 1;
    error("unexpected path or SD error",r);
    return -1;
}
static bool move_new(const char* src,const char* dest) {
    if (exists(dest)!=0) return error("destination occupied",0);
    Result rc=fsFsRenameFile(sd,src,dest);
    return R_SUCCEEDED(rc) || error("rename",rc);
}
static bool remove_owned(const char* path) {
    Result rc=fsFsDeleteFile(sd,path);
    return R_SUCCEEDED(rc) || error("scratch cleanup",rc);
}
static bool readfile(const char* path,const u8* hash,FsFile* dest) {
    FsFile f;
    Result r=fsFsOpenFile(sd,path,FsOpenMode_Read,&f);
    if(R_FAILED(r)) return error("open for hash",r);
    s64 len=0;
    r=fsFileGetSize(&f,&len);
    Sha256Context ctx;
    sha256ContextCreate(&ctx);
    bool ok=R_SUCCEEDED(r) && len==SIZE;
    for (u32 pos=0;ok && pos<SIZE;pos+=BLOCK) {
        u64 got=0;
        r=fsFileRead(&f,pos,buf,BLOCK,FsReadOption_None,&got);
        if(R_FAILED(r) || got!=BLOCK) {ok=false;break;}
        sha256ContextUpdate(&ctx,buf,BLOCK);
        if(dest) {
            if(pos==0) {
                if(buf[0x789]!=112 || buf[0x793]!=112 || buf[0x7cc]!=6 || buf[0x7cd]!=0) {
                    ok=false;break;
                }
                buf[0x789]=128;buf[0x793]=128;buf[0x7cc]=4;buf[0x7cd]=1;
            }
            r=fsFileWrite(dest,pos,buf,BLOCK,FsWriteOption_None);
            if (R_FAILED(r)) {ok=false;break;}
        }
    }
    fsFileClose(&f);
    if(!ok) return error("SD length, source or transfer",r);
    u8 digest[32];
    sha256ContextGetHash(&ctx,digest);
    return !memcmp(digest,hash,32) || error("unexpected SHA-256",0);
}
static bool install(void) {
    s64 space=0;
    Result rc=fsFsGetFreeSpace(sd,"/switch",&space);
    if(R_FAILED(rc) || space < SIZE+0x400000) return error("SD space",rc);
    if(!readfile(TARGET,before,NULL) || exists(TMP)!=0 || exists(BACKUP)!=0) return false;
    rc=fsFsCreateFile(sd,TMP,SIZE,0);
    if(R_FAILED(rc)) return error("new temporary file",rc);
    FsFile staging;
    rc=fsFsOpenFile(sd,TMP,FsOpenMode_Write,&staging);
    bool ok=R_SUCCEEDED(rc);
    if(ok) {
        ok=readfile(TARGET,before,&staging) && R_SUCCEEDED(fsFileFlush(&staging));
        fsFileClose(&staging);
    }
    if(!ok || !readfile(TMP,after,NULL) || !move_new(TARGET,BACKUP)) {
        remove_owned(TMP);
        return false;
    }
    if(!move_new(TMP,TARGET)) {
        if(move_new(BACKUP,TARGET)) remove_owned(TMP);
        return false;
    }
    return readfile(TARGET,after,NULL) && readfile(BACKUP,before,NULL);
}
static bool restore(void) {
    if(!readfile(BACKUP,before,NULL)) return false;
    int active=exists(TARGET), temp=exists(TMP);
    if(active==1 && temp==0) {
        if(!readfile(TARGET,after,NULL) || !move_new(TARGET,TMP)) return false;
    } else if(active!=0 || temp!=1 || !readfile(TMP,after,NULL)) return error("unexpected restore state",0);
    if(!move_new(BACKUP,TARGET)) {
        move_new(TMP,TARGET);
        return false;
    }
    return readfile(TARGET,before,NULL) && readfile(TMP,after,NULL) && remove_owned(TMP);
}
int main(int argc,char** argv) {
    (void)argc; (void)argv;
    consoleInit(NULL);
    printf("FRLG Timer1   audio experiment   " TOKEN "\n");
    sd=fsdevGetDeviceFileSystem("sdmc");
    int backup=sd?exists(BACKUP):-1;
    printf("Verifying %s...\n",backup==1?"restore":"temporary installation");
    consoleUpdate(NULL);
    bool ok=sd && exists(SELF)==1 && (backup==1 ? restore() : (backup==0 && install()));
    if(ok) {
        printf("\nVERIFIED   %s\n",backup?"ORIGINAL TIMER1 RESTORED":"TEMPORARY AUDIO ACTIVE");
        printf(TARGET "\n");
        for(unsigned i=0;i<32;i++)printf("%02x",(backup?before:after)[i]);
        printf("\n");
        if(backup) printf("Installer cleanup: %s\n",remove_owned(SELF)?"OK":"FAILED");
        else printf("Backup checked. Run this app once more to restore.\n");
    } else printf("STOPPED   Check state before continuing.\n");
    printf("Returning to hbmenu in 25 seconds.\n");
    consoleUpdate(NULL);
    for(int i=0;i<250 && appletMainLoop();i++)svcSleepThread(100000000ULL);
    consoleExit(NULL);
    return 0;
}
