// FRLG USB - game-specific companion for an already configured homebrew Switch.
#include <switch.h>
#include "protocol.h"

#define MS 1000000ULL
u32 __nx_applet_type=AppletType_None;
static u8 heap[0x60000] __attribute__((aligned(0x1000)));
static u8 wire[4096] __attribute__((aligned(0x1000)));
static u8 work[4096] __attribute__((aligned(0x1000)));
static bool ready, plugged;
static HiddbgHdlsSessionId pad_session;
static HiddbgHdlsHandle pad;
static u64 release_at, idle_at;
static u64 now(void) {return armTicksToNs(armGetSystemTick());}

void __libnx_initheap(void) {
    extern void *fake_heap_start, *fake_heap_end;
    fake_heap_start=heap;
    fake_heap_end=heap+sizeof(heap);
}

void __appInit(void) {
    if (R_FAILED(smInitialize())) return;
    if (!hosversionGet() && R_SUCCEEDED(setsysInitialize())) {
        SetSysFirmwareVersion f;
        if (R_SUCCEEDED(setsysGetFirmwareVersion(&f)))
            hosversionSet(MAKEHOSVERSION(f.major,f.minor,f.micro));
        setsysExit();
    }
    ready=R_SUCCEEDED(pmdmntInitialize()) && R_SUCCEEDED(pminfoInitialize());
}

static void unplug(void) {
    if (plugged) {
        HiddbgHdlsState lift={.battery_level=4};
        hiddbgSetHdlsState(pad,&lift);
        hiddbgDetachHdlsVirtualDevice(pad);
        hiddbgReleaseHdlsWorkBuffer(pad_session);
        hiddbgExit();
    }
    plugged=false;
    release_at=idle_at=0;
}

void __appExit(void) {
    unplug();
    if (ready) {pminfoExit(); pmdmntExit();}
    smExit();
}

static bool plug(void) {
    if (plugged) return true;
    if (R_FAILED(hiddbgInitialize())) return false;
    if (R_FAILED(hiddbgAttachHdlsWorkBuffer(&pad_session,work,sizeof(work)))) {
        hiddbgExit(); return false;
    }
    HiddbgHdlsDeviceInfo info={
        .deviceType=HidDeviceType_FullKey3,
        .npadInterfaceType=HidNpadInterfaceType_Bluetooth,
        .singleColorBody=0xff483629, .singleColorButtons=0xffdcfaff,
        .colorLeftGrip=0xff80a717,.colorRightGrip=0xff3185ed
    };
    if (R_FAILED(hiddbgAttachHdlsVirtualDevice(&pad,&info))) {
        hiddbgReleaseHdlsWorkBuffer(pad_session); hiddbgExit(); return false;
    }
    plugged=true;
    return true;
}

static void tick_pad(void) {
    if (!plugged) return;
    u64 t=now();
    if (release_at && t>=release_at) {
        HiddbgHdlsState up={.battery_level=4};
        if (R_FAILED(hiddbgSetHdlsState(pad,&up))) {unplug();return;}
        release_at=0;
    }
    if (t>=idle_at) unplug();
}

static bool tap(unsigned key) {
    if (release_at || !plug()) return false;
    HiddbgHdlsState down={.battery_level=4};
    if (key&1) down.buttons|=HidNpadButton_A;
    if (key&2) down.buttons|=HidNpadButton_B;
    if (key&4) down.buttons|=HidNpadButton_Minus;
    if (key&8) down.buttons|=HidNpadButton_Plus;
    if (key&128) down.buttons|=HidNpadButton_Down;
    if (R_FAILED(hiddbgSetHdlsState(pad,&down))) {unplug();return false;}
    release_at=now()+(key==15?120:50)*MS;
    idle_at=now()+5000*MS;
    return true;
}

static u64 identify(u64 *pid) {
    u64 id=0;
    if (R_FAILED(pmdmntGetApplicationProcessId(pid))) return 0;
    if (R_FAILED(pminfoGetProgramId(&id,*pid))) return 0;
    return id;
}

// No open game handle during a USB wait. Validate each field, including
// the current SaveBlock2 pointer, while the same game is paused.
static bool sample(u64 pid, Game g, const Request *r, u8 *out) {
    Handle h=0;
    u64 base=0;
    if (!g.seed || R_FAILED(svcDebugActiveProcess(&h,pid))) return false;
    bool ok=R_SUCCEEDED(svcGetInfo(&base,InfoType_HeapRegionAddress,h,0)) && base;
    for (unsigned i=0; ok && i<r->count; ++i) {
        Field f=r->fields[i];
        if (!allowed(g,f,0)) {
            u32 active=0;
            ok=f.size==2 && R_SUCCEEDED(svcReadDebugProcessMemory(&active,h,base+g.seed+12,4))
                && allowed(g,f,active);
        }
        if (ok) ok=R_SUCCEEDED(svcReadDebugProcessMemory(out,h,base+f.addr,f.size));
        out+=f.size;
    }
    svcCloseHandle(h);
    return ok;
}

static bool connected(void) {
    UsbState state;
    return R_SUCCEEDED(usbDsGetState(&state)) && state==UsbState_Configured;
}

#include "transfer.h"

static bool reply(const void *data, u32 len) {
    u32 n=0;
    memcpy(wire,&len,4);
    if (!transfer(true,4,false,&n)) return false;
    memcpy(wire,data,len);
    return transfer(true,len,false,&n);
}

static bool transaction(void) {
    u32 length=0, n=0;
    if (!transfer(false,4,true,&n) || n!=4) return false;
    memcpy(&length,wire,4);
    if (!header_ok(length) || !transfer(false,length,false,&n) ||
        !valid_packet(length,(char*)wire,n)) return false;
    wire[n-2]=0;
    Request r=parse_command((const char*)wire);
    if (r.op==BAD) return false;
    if (r.op==DETACH) {unplug();return true;}
    if (r.op==VERSION) return reply("FRLG-USB 1.0",sizeof("FRLG-USB 1.0"));
    u64 pid=0, id=identify(&pid);
    if (r.op==TITLE) return reply(&id,8);
    Game g=game_for(id);
    if (!g.seed) return false;
    if (plugged) idle_at=now()+5000*MS;
    if (r.op==READ) {
        u8 out[FT_MAX_PACKET];
        if (!sample(pid,g,&r,out)) return false;
        return reply(out,r.bytes);
    }
    if (r.op==RESET || r.op==CLICK || r.op==ASYNC_CLICK)
        return tap(r.op==RESET?15:r.key);
    return false;
}

int main(void) {
    if (!ready) return 1;
    unsigned delay=250;
    for (;;) {
        if (R_SUCCEEDED(usbCommsInitialize())) {
            usbCommsSetErrorHandling(false);
            while (!connected()) {
                UsbState state;
                if (R_FAILED(usbDsGetState(&state))) break;
                svcSleepThread(150*MS);
            }
            while (connected() && transaction()) delay=250;
            unplug();
            usbCommsExit();
        }
        svcSleepThread(delay*MS);
        if (delay<4000) delay*=2;
    }
}
